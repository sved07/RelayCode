import unittest
import json
import test_recovery
from test_swarm import reply
from relaycode import batches,quota,planner
from relaycode.swarm import Swarm
from relaycode.project import Project,digest
from relaycode.__main__ import Agent

def group(start,count):
    return "import unittest\nimport calc\nclass Cases(unittest.TestCase):\n"+"".join(
        f"    def test_add_{i}(self):\n        self.assertEqual(calc.add({i},1),{i+1})\n" for i in range(start,start+count))

class BatchTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_targets(self):
        self.assertEqual([batches.target(j["path"],j) for j in planner.inventory()["jobs"]],[0,0,0,0,0,15,10,0])
        self.assertFalse(batches.target("test_x.py",dict(goal="10 tests",base="old")))

    def test_cut(self):
        state=dict(names=[],groups=0,total=10,source="")
        for tail in ("    def test_cut(self):\n        self.assertEqual(", "    def test_cut(self):\n        self.assertTrue(1)"):
            result=batches.merge(state,"test_calc.py",group(0,3)+tail,True,["calc.py"])
            self.assertEqual(len(result["names"]),3)
            self.assertNotIn("test_cut",result["source"])

    def test_no_duplicate(self):
        state=dict(names=[],groups=0,total=10,source="")
        saved=batches.merge(state,"test_calc.py",group(0,5),False,["calc.py"])
        with self.assertRaises(ValueError):
            batches.merge(saved,"test_calc.py",group(0,5),False,["calc.py"])
        self.assertEqual(len(saved["names"]),5)

    def test_resume(self):
        t=Swarm(self.a)
        impl="def add(x,y): return x+y\n"
        (self.root/"calc.py").write_text(impl)
        f="test_calc.py"
        t.g=dict(task="Write 10 tests",contract="calc.add(x,y)",state="paused",approved=True,incremental=True,
            jobs={"calc.py":dict(role="developer",goal="add",needs=[],done=digest(impl)),
                  f:dict(role="tester",goal="10 tests",needs=["calc.py"],halted=True,rejected=3)})
        t.s.update(written=["calc.py"],step=1,swarm_budget=1)
        t.save()
        cut=reply(group(0,4)+"    def test_broken(self):\n        self.assertEqual(")
        cut["choices"][0]["finish_reason"]="length"
        self.tx.side_effect=[cut,reply(group(4,5)),reply(group(9,1))]
        t.command("resume")
        self.assertEqual(len(t.g["jobs"][f].get("chunks",{}).get("names",[])),4,self.log.getvalue())
        self.assertFalse((self.root/f).exists())
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        t.command("budget 3")
        t.command("resume")
        self.assertTrue((self.root/f).exists(),self.log.getvalue())
        self.assertEqual(t.s.get("test_count"),10,self.log.getvalue())
        self.assertEqual(quota.usage(t),3)
        self.assertEqual([json.loads(c.args[1]["messages"][-1]["content"])["batch"]["count"] for c in self.tx.call_args_list],[5,5,1])

    def test_inventory_sizes(self):
        import subprocess,sys
        (self.root/"calc.py").write_text("def add(x,y): return x+y\n")
        (self.root/"cli.py").write_text("import sys\nprint(int(sys.argv[1])+1)\n")
        for path,total in (("test_service.py",15),("test_cli.py",10)):
            state=dict(names=[],groups=0,total=total,source="")
            for i in range(0,total,5):
                raw=group(i,5)
                if path=="test_cli.py":
                    raw=raw.replace("import calc","import sys, subprocess")
                    for n in range(i,i+5):
                        raw=raw.replace(f"calc.add({n},1)",f"int(subprocess.check_output([sys.executable,'cli.py','{n}']))")
                state=batches.merge(state,path,raw,False,["cli.py" if total==10 else "calc.py"])
            (self.root/path).write_text(state["source"])
        run=subprocess.run([sys.executable,"-m","unittest"],cwd=self.root,capture_output=True,text=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertIn("Ran 25 tests",run.stderr)
