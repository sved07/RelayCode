from unittest.mock import Mock,patch
import unittest
import sys
from test_recovery import Recovery as Base, native
from relaycode.__main__ import Agent
from relaycode.checkpoint import configure, load_policy
from relaycode.project import Project


class Settings(unittest.TestCase):
    setUp=Base.setUp

    def task(self,mode):
        configure(self.a,mode)
        self.a.prompt=Mock(return_value=True)
        self.tx.side_effect=[
            native("list"), native("create_file",path="hello.py",content="print(9)"),
            native("read",path="hello.py"),native("run",argv=[sys.executable,"hello.py"]),
            native("done",text="Done")]
        self.a.work("Create hello.py")
        self.assertFalse(self.p.state["pending"])
        self.assertIn("Exit 0",self.log.getvalue())
        return self.a.prompt.call_count

    def test_all(self):
        self.assertEqual(self.task("1"),4)

    def test_shell(self):
        self.assertEqual(self.task("shell"),1)
        self.assertIn("UNSANDBOXED",self.a.prompt.call_args.args[0])

    def test_none(self):
        self.assertEqual(self.task("none"),0)

    def test_saved_policy(self):
        with patch("builtins.input",side_effect=["/settings","3","/exit"]):
            self.a.loop()
        self.assertEqual(Agent(self.p,self.r).policy,"none")
        self.assertEqual(load_policy(self.home,self.root/"other"),"all")
        configure(self.a,"all")
        self.assertEqual(Agent(self.p,self.r).policy,"all")

    def test_never_write_from_plan(self):
        configure(self.a,"none")
        self.p.state["mode"]="plan"
        self.tx.side_effect=[native("create_file",path="bad",content="x"),native("done",text="plan")]
        self.a.work("plan")
        self.assertFalse((self.root/"bad").exists())

    def test_automatic_wait(self):
        self.r.auto_wait=True
        self.r.ask=Mock(side_effect=[None,'{"action":"done","text":"ok"}'])
        self.r.wait=Mock(return_value=5)
        with patch("relaycode.__main__.time.sleep") as sleep:
            self.a.work("Say hello")
            sleep.assert_called_once_with(5)
        self.assertEqual(self.p.state["step"],1)

    def test_continue_after_16(self):
        self.tx.side_effect=[native("list") for _ in range(17)]+[native("done",text="Done")]
        self.a.work("Inspect")
        self.assertEqual(self.p.state["step"],18)

    def test_resume_skips_command(self):
        configure(self.a,"none")
        cmd=[sys.executable,"-c","open('log','a').write('x')"]
        self.r.ask=Mock(side_effect=['{"action":"list"}',None])
        self.a.work("log")
        import json
        self.r.ask=Mock(side_effect=[json.dumps(dict(action="run",argv=cmd)),None])
        self.a.work()
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        self.r.ask=Mock(side_effect=[json.dumps(dict(action="run",argv=cmd)),'{"action":"done","text":"ok"}'])
        Agent(p,self.r).work()
        self.assertEqual((self.root/"log").read_text(),"x")
        self.assertEqual(p.state["step"],4)

    def test_decline_shell(self):
        configure(self.a,"shell")
        self.a.prompt=Mock(return_value=False)
        self.tx.return_value=native("run",argv=[sys.executable,"-c","open('bad','w')"])
        self.a.work("Run")
        self.assertFalse((self.root/"bad").exists())
        self.assertTrue(self.p.state["pending"])

    def test_restored_test_action(self):
        configure(self.a,"none")
        self.p.state.update(step=16,task="run unittest",next_action={"action":"run"})
        self.p.save()
        (self.root/"test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n def test_a(self): pass\n")
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        self.tx.return_value=native("done",text="done")
        Agent(p,self.r).work()
        self.assertEqual(p.state["step"],18)
        self.assertEqual(p.state["test_count"],1)
        self.assertEqual(self.tx.call_count,1)

del Base
