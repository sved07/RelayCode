import json
import unittest
from unittest.mock import patch
import test_recovery
import test_repair
from relaycode import patches,trials
from relaycode.swarm import Swarm
from relaycode.project import Project
from relaycode.__main__ import Agent

SOURCE="""class Worker:
    def first(self):
        return 0

    def second(self):
        return 0
"""

class Patches(unittest.TestCase):
    def resolve(self,**edit):
        return patches.resolve(edit,SOURCE,*patches.window(SOURCE,3))

    def test_ambiguous(self):
        with self.assertRaises(ValueError):
            self.resolve(old="return 0",new="return 1")

    def test_range(self):
        self.assertEqual(self.resolve(start=3,end=3,old="        return 0",new="        return 1"),
                         SOURCE.replace("return 0","return 1",1))

    def test_symbol(self):
        self.assertEqual(self.resolve(symbol="Worker.first",new="def first(self):\n    return 1"),
                         SOURCE.replace("return 0","return 1",1))

    def test_class(self):
        self.assertEqual(self.resolve(symbol="Worker",new="class Worker: pass"),"class Worker: pass\n")

    def test_redaction(self):
        raw='def lookup():\n    password = "fake"\n    return 1'
        with self.assertRaises(ValueError):
            patches.resolve(dict(symbol="lookup",new="def lookup(): return 0"),raw,*patches.window(raw,2))

    def test_hidden_lines(self):
        text="x=1\n"*130+"def last(): return 1\n"
        with self.assertRaises(ValueError):
            patches.resolve(dict(symbol="last",new="def last(): return 2"),text,*patches.window(text,1))

    def test_stale(self):
        with self.assertRaises(ValueError):
            self.resolve(old="class Worker:",new="class Other:",version="stale")

    def test_group(self):
        report=dict(errors=[("setUpClass (test_server.A)","RuntimeError: timeout"),
                           ("test_models.A.test_str","AssertionError: mismatch\n- Task\n+ String")])
        self.assertEqual(trials.summary(report),{"test_server • RuntimeError":1,"test_models • AssertionError":1})

class Recovery(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    prepare=test_repair.RecoveryTests.prepare

    def test_invalid_retry(self):
        team=self.prepare()
        wrong=json.dumps(dict(reason="wrong",edits=[dict(path="calc.py",old="a - b",new="a+b")]))
        fixed=json.dumps(dict(reason="fix operator",edits=[dict(path="calc.py",symbol="add",new="def add(a,b): return a+b")]))
        self.r.ask.side_effect=[wrong,fixed]
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(team.g["attempt"],1)
        self.assertIn("1 | def add",self.r.ask.call_args.args[1][-1]["content"])

    def test_queue_resume(self):
        team=self.prepare()
        self.a.prompt=lambda q:"Candidate" not in q
        team.command("resume")
        self.assertEqual(len(team.g["queue"]),1)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        fresh=Swarm(Agent(p,self.r,lambda _:True))
        fresh.command("resume")
        self.assertEqual(fresh.g["state"],"complete",self.log.getvalue())
        self.r.ask.assert_called_once()

    def test_mixed(self):
        team=self.prepare()
        invalid=json.dumps(dict(reason="wrong",edits=[dict(path="calc.py",old="no",new="a+b")]))
        with patch("relaycode.debuggers.proposals",return_value=[invalid,self.r.ask.return_value]) as fn:
            team.command("resume")
        fn.assert_called_once()
        self.assertEqual(team.g["state"],"complete")

    def test_menu(self):
        self.prepare()
        with patch("builtins.input",side_effect=["/menu","2","/failures","/help work","/staus","/exit"]):
            self.a.loop()
        self.assertIn("Choose an action",self.log.getvalue())
        self.assertIn("Did you mean /status",self.log.getvalue())
        self.assertIn("files applied",self.log.getvalue())
        self.r.ask.assert_not_called()
