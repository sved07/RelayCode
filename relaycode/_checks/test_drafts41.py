import ast
import unittest
from types import SimpleNamespace
from unittest.mock import patch,Mock
import test_recovery
from relaycode import drafts,repair
from relaycode.quality import check_test
from relaycode.swarm import Swarm,worker
from relaycode.project import digest

F=chr(96)*3
SOURCE="from lib import fn\ndef test_fn():\n    assert fn()==2\n"
TEST="import unittest\nfrom lib import fn\nclass Case(unittest.TestCase):\n    def test_fn(self):self.assertEqual(fn(),2)\n"
def block(name,src,lang="python"):
    return "**"+name+"**\n"+F+lang+"\n"+src+"\n"+F+"\n"

class Drafts(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_file_boundary(self):
        bundle=block("lib.py","def fn():return 2")+block("test_fn.py",SOURCE)
        router=Mock()
        router.ask.return_value=bundle
        raw=worker(router,dict(path="test_fn.py",dependencies={"lib.py":""}))
        check_test("test_fn.py",raw,["lib.py"])
        self.assertNotIn("def fn",raw)
        self.assertIn("assert fn() == 2",raw)

    def test_ambiguous(self):
        for text in (block("a.py","a=1")*2,block("b.py","a=1")):
            with self.assertRaises(ValueError):drafts.select("a.py",text)

    def test_fixture(self):
        text=SOURCE.replace("test_fn()","test_fn(tmp_path)")
        self.assertEqual(drafts.test_source(text),text)

    def test_nested_markdown(self):
        doc="# Title\n"+F+"python\nprint('hello')\n"+F
        raw=block("lib.py","pass")+block("README.md",doc,"markdown")
        self.assertEqual(drafts.select("README.md",raw).strip(),doc)
        with self.assertRaises(ValueError):repair.check_document(raw)

    def test_callback(self):
        text="tasks=[lambda: i for i in range(4)]"
        self.assertIn("lambda i=i: i",drafts.bind_loop_values(text))
        correct="tasks=[lambda i=i: i for i in range(4)]"
        self.assertEqual(drafts.bind_loop_values(correct),correct)

    def test_compact(self):
        t=Swarm(self.a)
        jobs={f:dict(needs=[]) for f in ("lib.py","tests/test_a.py","test_b.py","test_empty.md","README.md")}
        t.g=dict(task="task",jobs=jobs,approved=True)
        t.s.update(benchmark40="id")
        drafts.compact(t)
        self.assertEqual(set(jobs),{"lib.py","test_b.py","README.md"})
        self.assertEqual(jobs["test_b.py"]["needs"],["lib.py"])
        self.assertNotIn("approved",t.g)

    def test_completed_jobs(self):
        t=Swarm(self.a)
        jobs={f:dict(needs=[]) for f in ("lib.py","test_a.py","test_b.py")}
        jobs["test_a.py"]["done"]="already"
        t.g=dict(task="task",jobs=jobs,approved=True)
        t.s.update(benchmark40="id")
        drafts.compact(t)
        self.assertEqual(len(jobs),3)

    def test_declined_write(self):
        t=Swarm(self.a)
        raw=block("test_x.py",TEST)+block("README.md","# Usage","markdown")
        (self.root/"README.md").write_text(raw)
        (self.root/"lib.py").write_text("def fn():return 2")
        jobs={"README.md":dict(done=digest(raw)),"lib.py":dict(done=digest("def fn():return 2")),"test_x.py":dict(needs=["lib.py"])}
        t.g=dict(task="tests",jobs=jobs)
        t.s.update(step=2,written=["lib.py","README.md"],case41="scheduler")
        t.save()
        self.a.prompt=lambda msg:"Apply edit to README.md" not in msg
        with patch("relaycode.benchmark.check",return_value={"tests":{"valid":True},"acceptance":{"valid":True}}):
            with self.assertRaisesRegex(ValueError,"declined"):drafts.recover(t)
        self.assertFalse((self.root/"test_x.py").exists())
        self.assertEqual((self.root/"README.md").read_text(),raw)
        self.assertNotIn("done",t.g["jobs"]["test_x.py"])

    def test_rejected_drafts(self):
        t=SimpleNamespace(g={})
        for i in range(8):drafts.record(t,"lib.py",{"feedback":"bad"},"sk-"+"x"*20)
        self.assertEqual(len(t.g["rejected41"]),6)
        self.assertNotIn("sk-",str(t.g))

    def test_contract(self):
        from relaycode import benchmark
        self.assertIn("dict[str,bytes]",benchmark.contract("versions"))
        self.assertIn("ONE sorted list",benchmark.contract("versions"))

    def test_bounded_wait(self):
        from relaycode import benchmark as b
        from relaycode.__main__ import Agent
        from relaycode.router import BIG
        from pathlib import Path
        import time
        args=SimpleNamespace(groq_free=True,bench_check=False,approvals="none",remaining41=10,
                             cooldowns41={},stop41=False)
        def refresh(router):
            router.routes=[("groq",BIG)]
        def command(team,arg):
            team.r.cooldown["groq"]=time.time()+4
            team.g=dict(state="paused",jobs={})
        with patch.object(Path,"home",return_value=self.home),patch.object(b.Router,"refresh",refresh),patch.object(b.Swarm,"command",autospec=True,side_effect=command) as calls,patch.object(b.time,"sleep") as wait:
            b.execute(self.root,"analysis",{},args,Agent,lambda _:True)
            wait.assert_called_once_with(4)
            self.assertEqual(calls.call_count,2)
            self.assertTrue(args.stop41)
            self.assertEqual(args.remaining41,6)
