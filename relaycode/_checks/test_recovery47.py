import json
import unittest
import test_recovery
from test_swarm import reply
from test_batches import group
from relaycode import batches,planner,reliability,benchmark,quota,coord33
from relaycode.project import Project,digest
from relaycode.swarm import Swarm
from relaycode.__main__ import Agent

def add(state,text,cut=False):
    return batches.merge(state,"test_calc.py",text,cut,["calc.py"])

def saved():
    return add(dict(total=8,names=[],groups=0,source=""),group(0,5))

class ResumeTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_mixed(self):
        s=saved()
        r=add(s,group(4,4))
        self.assertEqual(len(r["names"]),8)
        self.assertEqual(s["names"],r["names"][:5])
        self.assertEqual(r["source"].count("def test_add_4("),1)

    def test_renamed_repeat(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            add(saved(),group(3,1).replace("test_add_3","test_later"))

    def test_collision(self):
        self.assertIn("test_add_0_2",add(saved(),group(6,1).replace("test_add_6","test_add_0"))["names"])

    def test_cap(self):
        self.assertEqual(len(add(saved(),group(3,9))["names"]),8)

    def test_cut_repeat(self):
        self.assertEqual(len(add(saved(),group(4,3)+"    def test_cut(self):\n        self.assertEqual(",True)["names"]),7)

    def test_bad_source_unchanged(self):
        s=saved()
        with self.assertRaises(ValueError):add(s,group(4,3)+"print('unexpected')\n")
        self.assertEqual(s,saved())

    def test_suggestions(self):
        d={"path":"test_calc.py"}
        batches.prepare(dict(goal="8 tests. Cover: add | subtract",chunks=saved(),feedback="duplicate"),d)
        self.assertEqual(d["batch"]["suggestions"],["subtract"])
        self.assertEqual(d["batch"]["remaining"],3)

    def test_migration(self):
        impl="def add(x,y):return x+y\n"
        (self.root/"calc.py").write_text(impl)
        t=Swarm(self.a)
        f="test_calc.py"
        t.g=dict(task="Write 8 tests",contract="calc.add(x,y)",approved=True,state="paused",incremental=True,
            jobs={"calc.py":dict(role="developer",goal="add",needs=[],done=digest(impl)),
                  f:dict(role="tester",goal="8 tests",needs=["calc.py"],chunks=saved(),batch_migrated=True,
                         feedback="duplicate",halted=True,rejected=2,same_error=2)})
        t.s.update(case45="jobs",written=["calc.py"],step=1,swarm_budget=3)
        quota.Budget(t).reserve()
        t.save()
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        self.tx.side_effect=[reply(group(4,2)),reply(group(5,3))]
        t.command("resume")
        self.assertEqual(t.s.get("test_count"),8,self.log.getvalue())
        self.assertEqual(quota.usage(t),3)
        self.assertEqual(t.g["jobs"][f]["rejected"],2)
        self.assertEqual((self.root/"calc.py").read_text(),impl)

    def test_docs(self):
        self.assertEqual(reliability.clean_new_readme("# Guide\n## License\nMIT\n## Run\ncmd","build"),"# Guide\n## Run\ncmd")

    def test_preserve(self):
        for raw,task in [("## License\nMIT","include license"),("~~~\n## License\nMIT\n~~~","build"),
                         ("## License\nCustom terms","build"),("Copyright holder\n## License\nMIT","build")]:
            self.assertEqual(raw,reliability.clean_new_readme(raw,task))

    def test_plan(self):
        j=planner.parse(json.dumps(dict(jobs=[dict(path="a.py",needs="x.py, y.py",tables=[],signatures={"add":"(a,b)"})])))["jobs"][0]
        self.assertEqual(j["needs"],["x.py","y.py"])
        self.assertEqual(j["signatures"],["add(a,b)"])
        coord33.validate({"a.py":j},[])

    def test_reject_invalid(self):
        with self.assertRaises(ValueError):planner.parse('{"jobs":[{"path":"a.py","needs":[42]}]}')

    def test_scoring(self):
        row=dict(state="complete",unchanged=True,readme=True,review_issues=0,tests=dict(valid=True),
                 acceptance=dict(valid=True),requests=3,measured=3,attempts=3,tokens=500)
        self.assertTrue(benchmark.eligible(row))
        self.assertFalse(benchmark.eligible(dict(row,mixed_versions=True)))

    def test_planner_rate_limit(self):
        from urllib.error import HTTPError
        self.tx.side_effect=HTTPError("url",429,"wait",{"Retry-After":"7"},None)
        t=Swarm(self.a)
        t.g=dict(task="Build expression parser",jobs={},state="paused")
        t.save()
        t.command("resume")
        self.assertTrue(t.g.get("route_pause"),self.log.getvalue())
        self.assertEqual(quota.usage(t),1)
        self.assertGreater(self.r.wait(*self.r.routes[0]),0)

    def test_reply_breaks_outage_streak(self):
        t=Swarm(self.a)
        f="calc.py"
        t.g=dict(task="Build calc.py",contract="add",jobs={f:dict(goal="add",needs=[],role="developer")})
        t.outages[f]=3
        self.tx.return_value=reply("def add(x,y): return x+y")
        t.batch([f],["groq"])
        self.assertNotIn(f,t.outages)
        self.assertIn("draft",t.g["jobs"][f])
