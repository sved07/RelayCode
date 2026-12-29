import unittest
from unittest.mock import Mock, patch
import os
import io
import json
from pathlib import Path
import tempfile
from contextlib import redirect_stdout
from urllib.error import HTTPError
from relaycode.project import Project, clean
from relaycode.router import BIG, CODER, SMALL, Router, eligible
from relaycode.__main__ import Agent


def answer(**kwargs):
    return {"choices":[{"message":{"content":json.dumps(kwargs)}}]}


def limit():
    return HTTPError("",429,"limit",{"Retry-After":"120"},None)


class Workflow(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.home=self.root/".private"
        (self.root/"agents.md").write_text("My project notes\n")
        self.p=self.open()
        self.tx=Mock()
        self.r=Router(self.p.state["cooldown"],transport=self.tx)
        self.r.routes=[("groq",BIG),("groq",SMALL),("openrouter",BIG+":free")]
        self.a=Agent(self.p,self.r,lambda _:True)
        out=redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__,None,None,None)

    def open(self):
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        return p

    def test_switch_after_edit(self):
        self.p.state["mode"]="code"
        self.tx.side_effect=[answer(action="edit",path="a.py",old="",new="x=1\n"),limit(),
                             answer(action="done",text="Saved a.py")]
        self.a.work("Write a.py")
        self.assertEqual([c.args[0] for c in self.tx.call_args_list],["groq","groq","openrouter"])
        self.assertEqual(self.tx.call_args_list[1].args[1]["messages"][-1],self.tx.call_args_list[2].args[1]["messages"][-1])
        self.assertIn("Applied edit to a.py",str(self.tx.call_args.args))
        self.assertEqual((self.root/"a.py").read_text(),"x=1\n")
        self.assertTrue(self.p.memory().startswith("My project notes\n"))
        self.assertFalse(self.open().state["pending"])

    def test_exhaustion_restart(self):
        self.tx.side_effect=[limit(),limit()]
        self.a.work("Plan a test")
        restored=self.open()
        self.assertEqual(restored.state["task"],"Plan a test")
        self.assertTrue(restored.state["pending"])
        self.assertEqual(len(restored.state["cooldown"]),2)
        restored.state["cooldown"].clear()
        self.tx.side_effect=[answer(action="done",text="Add regression test")]
        router=Router(restored.state["cooldown"],transport=self.tx)
        router.routes=self.r.routes
        Agent(restored,router).work()
        self.assertEqual(restored.state["plan"],"Add regression test")

    def test_read_only(self):
        for op in ("edit","run"):
            with self.assertRaises(ValueError):
                self.p.tool({"action":op},lambda _:True)

    def test_protected_paths(self):
        (self.root/"link").symlink_to(self.home)
        for f in ("../file","/tmp/file","link/key",".env","agents.md",".git/config"):
            with self.assertRaises(ValueError):
                self.p.path(f)

    def test_rejected_edit(self):
        self.p.state["mode"]="code"
        self.p.tool(dict(action="edit",path="x",old="",new="ok"),lambda _:False)
        self.assertFalse((self.root/"x").exists())

    def test_stale_file(self):
        self.p.state["mode"]="code"
        f=self.root/"app.py"
        f.write_text("first")
        self.p.tool(dict(action="read",path="app.py"),lambda _:True)
        f.write_text("changed")
        with self.assertRaises(ValueError):
            self.p.tool(dict(action="edit",path="app.py",old="first",new="second"),lambda _:True)
        self.assertEqual(f.read_text(),"changed")

    def test_skills(self):
        skill=dict(name="pytest-tips",description="pytest workflow",steps="Run selected tests")
        Agent(self.p,self.r,lambda _:False).learn(skill)
        self.assertFalse(self.a.skill_files())
        self.a.learn(skill)
        self.p.state["task"]="Use pytest"
        self.assertIn("Run selected tests",self.a.retrieve()[0])

    def test_hf_filter(self):
        route=dict(status="live",provider="test",is_free=True,pricing=dict(input=0,output=0))
        row=dict(id=CODER,providers=[route])
        self.assertEqual(list(eligible("hf",[row])),[CODER+":test"])
        for prices in ({},{"input":0,"output":1},{"input":0,"output":0,"cache":1}):
            route["pricing"]=prices
            self.assertFalse(list(eligible("hf",[row])))

    def test_openrouter_filter(self):
        rows=[dict(id=name,pricing={"prompt":"0","completion":"0"}) for name in (BIG,BIG+":free","other:free")]
        self.assertEqual(list(eligible("openrouter",rows)),[BIG+":free"])

    @patch.dict(os.environ,{"GROQ_API_KEY":"fake","HF_TOKEN":"","OPENROUTER_API_KEY":""})
    def test_no_unconfirmed_groq(self):
        self.r.refresh()
        self.tx.assert_not_called()
        self.assertFalse(self.r.routes)
        self.assertNotIn("fake",clean("fake"))

    def test_shell(self):
        self.p.state["mode"]="code"
        import sys
        result=self.p.tool(dict(action="run",argv=[sys.executable,"-c","print(12*12)"]),lambda _:True)
        self.assertIn("Exit 0",result)
        self.assertIn("144",result)

    def test_hf_switch(self):
        self.r.routes=[("groq",BIG),("hf",CODER+":test")]
        self.tx.side_effect=[limit(),{"data":[dict(id=CODER,providers=[
            dict(provider="test",status="live",is_free=True,pricing=dict(input=0,output=0))])]},
            answer(action="done",text="test plan")]
        self.a.work("Plan")
        self.assertEqual(self.tx.call_args.args[0],"hf")
        self.assertEqual(self.p.state["plan"],"test plan")

    def test_groq_reasoning_parameters(self):
        self.tx.return_value = {"choices":[{"finish_reason":"stop","message":{"content":"{\"action\":\"done\",\"text\":\"ok\"}","reasoning":"separate"}}]}
        self.a.work("Plan")
        body = self.tx.call_args.args[1]
        self.assertEqual(body["max_completion_tokens"],8192)
        self.assertEqual(body["reasoning_effort"],"low")
        self.assertNotIn("max_tokens",body)
        self.assertNotIn("response_format",body)
        self.assertEqual({t["function"]["name"] for t in body["tools"]},{"read","list","done"})
        self.assertEqual([m["role"] for m in body["messages"]],["system","user"])
        self.assertEqual(self.p.state["plan"],"ok")

    def test_local_format_recovery(self):
        self.tx.side_effect=[{"choices":[{"message":{"content":"not JSON"}}]},answer(action="done",text="ok")]
        self.a.work("Plan")
        self.assertIn("correction",str(self.tx.call_args.args))
        self.assertEqual(self.p.state["plan"],"ok")

    def test_truncated_response_fallback(self):
        self.r.routes = [("groq",BIG),("groq",SMALL)]
        self.tx.side_effect = [{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]},answer(action="done",text="ok")]
        self.a.work("Plan")
        self.assertEqual(self.tx.call_args.args[1]["model"],SMALL)
        self.assertEqual(self.p.state["plan"],"ok")
