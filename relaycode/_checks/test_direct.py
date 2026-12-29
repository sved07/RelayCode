import unittest
from relaycode import direct
import test_repair

class Direct(unittest.TestCase):
    def test_prose_and_fence(self):
        self.assertEqual(direct.parse("Here is the code.\n```python\ndef add(a,b): return a+b\n```\nDone.", "calc.py","def add(a,b): return a-b\n"),"def add(a,b): return a+b\n")
    def test_api_preserved(self):
        with self.assertRaises(ValueError):
            direct.parse("def add(a): return a","calc.py","def add(a,b): return a-b\n")
    def test_ambiguous_blocks(self):
        with self.assertRaises(ValueError):
            direct.extract("```python\nx=1\n```\n```python\nx=2\n```")
    def test_traceback_target(self):
        self.assertEqual(direct.target({},'test_service.Case.test_a\n File "/tmp/validation.py", line 4, in check',["db.py","validation.py","service.py"]),"validation.py")

class Integration(unittest.TestCase):
    setUp=test_repair.RecoveryTests.setUp
    prepare=test_repair.RecoveryTests.prepare
    def test_repair_without_patch_format(self):
        team=self.prepare()
        self.r.ask.return_value="Here is the repaired file:\n```python\ndef add(a,b): return a+b\n```"
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertIn('"repair_protocol": "python_source"',self.r.ask.call_args.args[1][-1]["content"])
        self.r.ask.assert_called_once()
        self.assertEqual((self.root/"test_calc.py").read_text(),test_repair.TEST)

    def test_rejected_cluster_stops_after_two_proposals(self):
        team=self.prepare()
        self.r.ask.return_value="def add(a,b): return a-b-1\n"
        team.command("resume")
        self.assertEqual(team.g["state"],"paused",self.log.getvalue())
        self.assertEqual(self.r.ask.call_count,2)
        self.assertEqual((self.root/"calc.py").read_text(),"def add(a,b): return a-b\n")
