import json
import unittest
from unittest.mock import Mock
import test_recovery
from relaycode.project import digest
from relaycode.swarm import Swarm
from relaycode.repair import check_document, local_repairs, review_sources

TEST="""import unittest
from calc import add
class Cases(unittest.TestCase):
    def test_sum(self):
        self.assertEqual(add(2, 3), 5)
"""

class RecoveryTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def prepare(self, target="calc.py"):
        files={"calc.py":"def add(a,b): return a-b\n","test_calc.py":TEST}
        jobs={}
        for f,raw in files.items():
            (self.root/f).write_text(raw)
            jobs[f]=dict(done=digest(raw),role="worker",goal=f,needs=[])
        task="Write and run 1 unittest test"
        self.p.state.update(task=task,written=list(files),step=2,
            swarm=dict(task=task,approved=True,jobs=jobs))
        self.a.learning=False
        self.team=Swarm(self.a)
        self.team.save()
        self.a.local_test(automatic=True)
        self.r.ask=Mock(return_value=json.dumps(dict(reason="operator",edits=[
            dict(path=target,old="a-b",new="a+b")])))
        return self.team

    def test_repair(self):
        team=self.prepare()
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(team.g["attempt"],1)
        self.assertEqual(self.p.state["test_count"],1)
        self.assertEqual((self.root/"test_calc.py").read_text(),TEST)
        self.r.ask.assert_called_once()

    def test_no_test_patch(self):
        team=self.prepare("test_calc.py")
        team.command("resume")
        self.assertIn("outside authorized",self.log.getvalue())
        self.assertEqual((self.root/"test_calc.py").read_text(),TEST)
        self.assertEqual(team.g["state"],"paused")

    def test_budget(self):
        team=self.prepare()
        team.command("repairs 0")
        team.command("resume")
        self.r.ask.assert_not_called()
        self.assertEqual(team.g["state"],"paused")

    def test_decline_and_continue(self):
        team=self.prepare()
        self.a.prompt=lambda q: "Apply edit" not in q
        team.command("resume")
        self.assertIn("draft",team.g["jobs"]["calc.py"],self.log.getvalue())
        self.a.prompt=lambda q:True
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.r.ask.assert_called_once()

    def test_fewer_tests(self):
        team=self.prepare()
        team.g["floor"]=2
        team.command("resume")
        self.assertEqual(team.g["state"],"paused")
        self.assertIn("Fewer tests",self.log.getvalue())

    def test_docs(self):
        with self.assertRaises(ValueError):
            check_document("import json\nclass Expense: pass")
        check_document("# Example\n```python\nimport json\nclass Expense: pass\n```")

    def test_missing_export(self):
        self.assertTrue(review_sources({"x.py":"from y import abc","y.py":"a=1"}))

    def test_import(self):
        raw="import unittest\nassert json.dumps(1)=='1'\n"
        files={"test_a.py":raw}
        self.assertFalse(local_repairs(files,"unrelated"))
        result=local_repairs(files,"test_a.py name 'json' is not defined")
        self.assertEqual(result["test_a.py"],"import json\n"+raw)
