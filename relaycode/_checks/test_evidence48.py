import unittest,json,ast
from unittest.mock import patch
import test_quality,test_recovery,test_repair
from relaycode import evidence48 as e, planner, benchmark, reliability, trials
from relaycode.swarm import Swarm
from test_swarm import reply

MSG="""import unittest
from calc import add
class Cases(unittest.TestCase):
    def test_error(self):
        with self.assertRaises(ValueError) as cm:
            add(1,2)
        self.assertIn("overlap",str(cm.exception))
"""
RANGE="""import unittest
class Check(unittest.TestCase):
    def test_version(self):
        bounds={'one':(1,2)}
        result=choose(db,bounds)
        self.assertEqual(result['one'],3)
"""
class Evidence(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    team=test_quality.Quality.team

    def test_range(self):
        with self.assertRaisesRegex(ValueError,"outside"):
            reliability.public_calls(RANGE,"inclusive version limits",{})
        reliability.public_calls(RANGE.replace("],3","],2"),"inclusive version limits",{})
        reliability.public_calls(RANGE,"matrix dimensions",{})

    def test_wording(self):
        with self.assertRaisesRegex(ValueError,"wording"):
            reliability.public_calls(MSG,"raise ValueError",{})
        reliability.public_calls(MSG,"error message must include overlap",{})

    def test_root(self):
        code="def f(src):\n for a in src.rglob('*'):\n  if a.is_symlink():raise ValueError"
        self.assertTrue(list(e.warnings({"m.py":code},"Reject symlinks")))
        self.assertFalse(list(e.warnings({"m.py":code.replace(" for a"," if src.is_symlink():raise ValueError\n for a")},"Reject symlinks")))

    def test_queue(self):
        src="import sqlite3\nc=sqlite3.connect('x',isolation_level=None)\ndef move():\n c.execute('SELECT MAX(x) from q')\n c.execute('UPDATE q set x=1')"
        self.assertEqual(len(list(e.warnings({"q.py":src},""))),2)
        self.assertEqual(len(list(e.warnings({"README.md":"exactly once"},""))),1)

    def test_single(self):
        t=Swarm(self.a)
        t.g=dict(task=benchmark.contract("expr"),jobs={},bad_plans=1)
        plan,graph,*_=planner.build(t,"","")
        self.assertEqual(set(graph),{"expression.py","test_expression.py","README.md"})
        self.tx.assert_not_called()
        (self.root/"old.py").touch()
        self.assertIsNone(planner.minimal(t))

    def test_multiple(self):
        t=Swarm(self.a)
        t.g=dict(task="src.py and target.py with 8 unittest tests",jobs={})
        self.assertIsNone(planner.minimal(t))

    def test_pause_without_writing_tests(self):
        team=self.team({"test_calc.py":MSG,"calc.py":"def add(x,y):raise ValueError('nested')"},task="raise ValueError",pending=["README.md"])
        team.s["case45"]="sync"
        team.command("resume")
        self.assertIn("test_calc.Cases.test_error",team.g.get("disputes48",{}),self.log.getvalue())
        self.assertEqual((self.root/"test_calc.py").read_text(),MSG)
        self.assertFalse((self.root/"README.md").exists())
        self.tx.assert_not_called()

    def test_review_cache(self):
        files={"test_calc.py":test_repair.TEST}
        team=self.team(files,task="Choose the highest allowed option")
        team.s["case45"]="expr"
        key="test_calc.Cases.test_sum"
        base=dict(errors=[(key,"AssertionError")])
        payload={"disputes":[dict(id=key,quote="highest allowed",reason="Outside permitted range")]}
        self.tx.return_value=reply(json.dumps(payload))
        self.assertIn(key,e.disputed(team,files,base))
        self.assertIn(key,e.disputed(team,files,base))
        self.assertEqual(self.tx.call_count,1)

    def test_unsupported_claim(self):
        files={"test_calc.py":test_repair.TEST}
        team=self.team(files,task="Return sum")
        team.s["case45"]="expr"
        key="test_calc.Cases.test_sum"
        self.tx.return_value=reply(json.dumps({"disputes":[dict(id=key,quote="invented requirement",reason="Outside permitted range")]}))
        self.assertFalse(e.disputed(team,files,dict(errors=[(key,"AssertionError")])))

    def test_docs_last(self):
        t=self.team({"test_calc.py":test_repair.TEST,"calc.py":"def add(x,y):return x+y"},pending=["README.md"])
        t.s["case45"]="expr"
        self.tx.return_value=reply("# Example\nRun python3 -m unittest")
        t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        out=self.log.getvalue()
        self.assertLess(out.index("Ran 1 test"),out.index("Assigned"))

    def test_backtracking(self):
        source="def search(items):\n for x in items:\n  if not x:continue\n  return x"
        for token in ("return None","break","raise ValueError"):
            self.assertTrue(e.regression("Backtrack on missing items",source,source.replace("continue",token)))
        self.assertFalse(e.regression("Find first",source,source.replace("continue","break")))
        self.assertFalse(e.regression("backtracking",source,source))

    def test_diagnose_readonly(self):
        (self.root/"sync").mkdir()
        (self.root/"sync"/"test_demo.py").write_text(MSG+"\nraise RuntimeError")
        e.diagnose(self.root,{"sync":{}},benchmark.contract,benchmark.snapshot)
        self.assertIn("wording",self.log.getvalue())
        self.assertFalse((self.root/"relay-results.json").exists())

    def test_malformed_plan(self):
        t=Swarm(self.a)
        t.g=dict(task=benchmark.contract("expr"),jobs={})
        self.tx.return_value=reply("{")
        plan,graph,*_=planner.build(t,"","")
        self.assertEqual(t.g["plan_source"],"local single module")
        self.assertEqual(self.tx.call_count,1)
        self.assertEqual(plan["contract"],t.g["task"])

    def alias_team(self):
        import tempfile
        from pathlib import Path
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        alias=Path(temp.name)/"var"
        alias.symlink_to(self.root.resolve(),target_is_directory=True)
        team=Swarm(self.a)
        team.g=dict(task=benchmark.contract("expr"),jobs={})
        home_patch=patch.object(team.p,"home",alias/self.home.name)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        return team

    def test_alias_after_malformed_plan(self):
        team=self.alias_team()
        self.tx.return_value=reply("{")
        _,graph,*_=planner.build(team,"","")
        self.assertEqual(set(graph),{"expression.py","test_expression.py","README.md"})
        self.assertEqual(self.tx.call_count,1)

    def test_alias_resume_without_network(self):
        team=self.alias_team()
        team.g["plan_pause"]="No planner response"
        planner.build(team,"","")
        self.assertEqual(team.g["plan_source"],"local single module")
        self.tx.assert_not_called()

    def test_alias_blocks_existing_code(self):
        team=self.alias_team()
        (self.root/"existing.py").write_text("x=1")
        self.assertIsNone(planner.minimal(team))

    def test_alias_blocks_extra_link(self):
        team=self.alias_team()
        (self.root/"extra").symlink_to(self.home.resolve(),target_is_directory=True)
        self.assertIsNone(planner.minimal(team))
