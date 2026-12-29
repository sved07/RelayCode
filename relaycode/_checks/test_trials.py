import json
import unittest
from unittest.mock import Mock
import test_quality
import test_recovery
from relaycode import trials,contracts
from relaycode.project import digest
from relaycode.swarm import Swarm

def report(ok,bad,skip=()):
    return dict(count=len(ok)+len(bad)+len(skip),ok=ok,
                errors=[[i,"TypeError: failed"] for i in bad],skipped=skip)

def patch(old,new,path="calc.py"):
    return json.dumps(dict(reason="try change",edits=[dict(path=path,old=old,new=new)]))

TEST="""import unittest
from calc import answer
class Tests(unittest.TestCase):
    def test_a(self): self.assertEqual(answer(0),0)
    def test_b(self): self.assertEqual(answer(1),1)
"""
SRC="def answer(x): return 0\n"

class TrialTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    team=test_quality.Quality.team

    def test_new_failure_even_when_total_improves(self):
        self.assertIn("lost",trials.compare(report(["x"],["a","b"]),report(["a","b"],["x"])))

    def test_lost_case(self):
        self.assertIn("Fewer",trials.compare(report(["x"],["y"]),report(["x"],[])))

    def test_disappearing_failure(self):
        self.assertIn("disappeared",trials.compare(report([],["y"]),report(["z"],[])))

    def test_skip(self):
        self.assertIn("skipped",trials.compare(report(["x"],["y"]),report(["x"],[],["y"])))

    def test_assertions(self):
        with self.assertRaises(ValueError):
            trials.check_assertions(TEST,TEST.replace("answer(0)","0"))

    def test_contract(self):
        files={"calc.py":SRC,"client.py":"from calc import answer\nanswer(1,2)"}
        self.assertIn("too many",next(iter(contracts.violations(files))))
        files["client.py"]="from calc import missing"
        self.assertIn("missing",next(iter(contracts.violations(files))))

    def test_broken_import_rejected(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.p.state["repair_limit"]=1
        self.r.ask=Mock(return_value=patch("def answer","def wrong"))
        t.command("resume")
        self.assertIn("New interface mismatch",self.log.getvalue())
        self.assertEqual((self.root/"calc.py").read_text(),SRC)

    def test_regression_then_success(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.r.ask=Mock(side_effect=[patch("return 0","return 1"),patch("return 0","return x")])
        t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.assertEqual(t.g["attempt"],2)
        self.assertIn("Rejected",t.g["decisions"][0])
        self.assertEqual(len(self.p.state["undo"]),1)

    def test_legacy_change(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.p.state["undo"]=[dict(path="calc.py",after=digest(SRC),before=SRC.replace("return 0","return x"))]
        t.g.update(attempt=4,last_diagnosis="legacy change")
        t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.tx.assert_not_called()

    def test_parallel(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.r.routes=[("groq","one"),("openrouter","two")]
        self.tx.side_effect=lambda p,b:test_recovery.plain(patch("return 0","return 1" if p=="groq" else "return x"))
        t.command("debug 2")
        t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.assertEqual(self.tx.call_count,2)

    def test_revert_partial(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST,"extra.py":"x=0"})
        self.a.prompt=lambda q: "Apply edit to extra.py" not in q
        self.r.ask=Mock(return_value=json.dumps(dict(reason="two files",edits=[
            dict(path="calc.py",old="return 0",new="return x"),dict(path="extra.py",old="x=0",new="x=1")])))
        t.command("resume")
        self.assertIn("candidate",t.g,self.log.getvalue())
        self.assertEqual((self.root/"calc.py").read_text(),SRC)
        self.a.prompt=lambda _:True
        Swarm(self.a).command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.r.ask.assert_called_once()

    def test_decline_trial(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.r.ask=Mock(return_value=patch("return 0","return x"))
        self.a.prompt=lambda q:"Candidate" not in q
        t.command("resume")
        self.assertEqual(t.g.get("attempt",0),0)
        self.assertEqual((self.root/"calc.py").read_text(),SRC)

    def test_budget(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.r.ask=Mock(return_value=patch("return 0","return 1"))
        t.command("calls 1")
        t.command("resume")
        self.assertEqual(t.g["state"],"paused")
        self.r.ask.assert_called_once()
        self.assertIn("Diagnosis budget",self.log.getvalue())

    def test_regression_56(self):
        suite="import unittest\nfrom validation import validate\nclass Test(unittest.TestCase):\n"
        for i in range(56):
            suite+=f"    def test_case_{i}(self): self.assertEqual(validate({i}),True)\n"
        old="def validate(n):\n    if n<21: raise ValueError('example')\n    return n>=23\n"
        t=self.team({"validation.py":old,"test_validation.py":suite})
        self.p.state["repair_limit"]=1
        self.r.ask=Mock(return_value=patch("n>=23","n>=24","validation.py"))
        t.command("resume")
        self.assertIn("Baseline • 56 run • 23",self.log.getvalue())
        self.assertIn("Candidate • 56 run • 24",self.log.getvalue())
        self.assertIn("Rejected",t.g["decisions"][0])
        self.assertEqual((self.root/"validation.py").read_text(),old)

    def test_live_only_regression(self):
        t=self.team({"calc.py":SRC,"test_calc.py":TEST})
        self.p.state["repair_limit"]=1
        new=f"return 1 if __import__('os').getcwd()=={str(self.root.resolve())!r} else x"
        self.r.ask=Mock(return_value=patch("return 0",new))
        t.command("resume")
        self.assertIn("Rolled back",self.log.getvalue())
        self.assertEqual((self.root/"calc.py").read_text(),SRC)
        self.assertNotIn("tested",self.p.state)
