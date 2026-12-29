import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from relaycode.actions import decode
from relaycode.__main__ import Agent
from relaycode.project import Project
from relaycode.router import BIG, Router, eligible
from relaycode.verification import outstanding, observe

TASK = ("Create a Python script named linked_list.py that reverses a singly linked list. "
        "Create test_linked_list.py using unittest. Run the tests and verify that they pass.")
SOURCE = """class ListNode:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next

def reverse_linked_list(head):
    prev = None
    while head:
        head.next, prev, head = prev, head, head.next
    return prev
"""
TESTS = """import unittest
from linked_list import ListNode, reverse_linked_list

class ReverseTests(unittest.TestCase):
    def test_empty(self):
        self.assertIsNone(reverse_linked_list(None))

    def test_single(self):
        first = ListNode(8)
        self.assertIs(reverse_linked_list(first), first)

    def test_order_and_identity(self):
        first, middle, last = ListNode(1), ListNode(2), ListNode(3)
        first.next, middle.next = middle, last
        self.assertIs(reverse_linked_list(first), last)
        self.assertIs(last.next, middle)
        self.assertIs(middle.next, first)
        self.assertIsNone(first.next)
"""


def native(name, **args):
    call = {"function":{"name":name,"arguments":json.dumps(args)}}
    return {"choices":[{"finish_reason":"tool_calls","message":{"content":None,"tool_calls":[call]}}]}


def plain(content):
    return {"choices":[{"finish_reason":"stop","message":{"content":content}}]}


class Recovery(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.home=self.root/".local"
        self.p=Project(self.root,self.home)
        self.addCleanup(self.p.db.close)
        self.p.state.update(mode="code",task=TASK,pending="Continue latest request")
        self.tx=Mock()
        self.r=Router(self.p.state["cooldown"],True,self.tx)
        self.r.routes=[("groq",BIG)]
        self.a=Agent(self.p,self.r,lambda _:True)
        self.log=io.StringIO()
        out=redirect_stdout(self.log)
        out.__enter__()
        self.addCleanup(out.__exit__,None,None,None)

    def test_resume_with_real_unittest(self):
        f=self.root/"linked_list.py"
        f.write_text(SOURCE)
        self.p.save("Applied edit to linked_list.py")
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        self.tx.side_effect=[
            native("create_file",path=f.name,content="WRONG"),
            native("done",text="All done"),
            native("read",path=f.name),
            native("create_file",path="test_linked_list.py",content=TESTS),
            native("done",text="Tests passed"),
            native("run",argv=["python3","-m","unittest","-v"]),
            native("done",text="Tests passed")]
        Agent(p,self.r,lambda _:True).work()
        self.assertEqual(f.read_text(),SOURCE)
        self.assertIn("Ran 3 tests",self.log.getvalue())
        self.assertIn("Tests unverified",self.log.getvalue())
        self.assertFalse(p.state["pending"])
        self.assertTrue(p.state["tested"])
        f.write_text("changed")
        self.assertIn("unverified",outstanding(p,""))

    def test_zero_tests(self):
        for f in ("linked_list.py","test_linked_list.py"):
            (self.root/f).touch()
        action=dict(action="run",argv=["python3","-m","unittest"])
        observe(self.p,action,self.p.tool(action,lambda _:True))
        self.assertIn("unverified",outstanding(self.p,""))

    def test_reject_failed_tests(self):
        observe(self.p,dict(action="run",argv=["pytest"]),"Exit 1 • pytest\n1 passed, 1 failed")
        self.assertNotIn("tested",self.p.state)

    def test_multi(self):
        self.assertEqual(decode('{"action":"list"}{"action":"run","argv":["whoami"]}'),{"action":"list"})
        with self.assertRaises(ValueError):
            decode('{"action":"list"}extra')

    def test_native_rejected(self):
        self.tx.side_effect=[HTTPError("",400,"bad",{},io.BytesIO(b'{"error":{"code":"tool_use_failed"}}')),
                             plain('{"action":"list"}')]
        self.r.ask("code",self.a.context())
        self.assertIn("tools",self.tx.call_args_list[0].args[1])
        self.assertNotIn("tools",self.tx.call_args.args[1])

    def test_replace(self):
        f=self.root/"a.py"
        f.write_text("x")
        action=dict(action="replace_file",path=f.name,content="y")
        with self.assertRaises(ValueError):
            self.p.tool(action,lambda _:True)
        self.p.tool(dict(action="read",path=f.name),lambda _:True)
        self.p.tool(action,lambda _:True)
        self.assertEqual(f.read_text(),"y")

    def test_cd(self):
        with patch("builtins.input",side_effect=["cd ~/Downloads","/pwd","/status","/exit"]):
            self.a.loop()
        self.assertEqual(self.p.state["task"],TASK)
        self.tx.assert_not_called()

    def test_gemma(self):
        gemma="google/gemma-4-31b-it:free"
        row=dict(id=gemma,pricing=dict(prompt="0.0000",completion="0"))
        self.assertEqual(list(eligible("openrouter",[row])),[gemma])
        row["pricing"]["request"]="0.01"
        self.assertFalse(list(eligible("openrouter",[row])))

    def test_mac_python_alias_missing(self):
        import sys
        (self.root/"linked_list.py").write_text(SOURCE)
        (self.root/"test_linked_list.py").write_text(TESTS)
        approval = Mock(return_value=True)
        with patch("relaycode.project.shutil.which",return_value=None):
            action=dict(action="run",argv=["python","-m","unittest","test_linked_list.py"])
            result=self.p.tool(action,approval)
        self.assertIn(sys.executable, approval.call_args.args[0])
        self.assertIn("Ran 3 tests",result)
        self.assertTrue(result.startswith("Exit 0 "))
        observe(self.p,action,result)
        self.assertEqual(outstanding(self.p,""),"")
        self.assertEqual(action["argv"][0],"python")

    def test_missing_executable_no_approval(self):
        approve = Mock(return_value=True)
        with patch("relaycode.project.shutil.which",return_value=None):
            with self.assertRaisesRegex(ValueError,"Executable not on PATH"):
                self.p.tool(dict(action="run",argv=["missing-command"]),approve)
        approve.assert_not_called()

    def test_local_test_tool_no_inference(self):
        (self.root/"linked_list.py").write_text(SOURCE)
        (self.root/"test_linked_list.py").write_text(TESTS)
        old=self.p.state["pending"]
        self.a.local_test()
        self.tx.assert_not_called()
        self.assertIn("Ran 3 tests",self.log.getvalue())
        self.assertEqual(outstanding(self.p,""),"")
        self.assertEqual(self.p.state["pending"],old)
        restored=Project(self.root,self.home)
        self.addCleanup(restored.db.close)
        self.assertEqual(outstanding(restored,""),"")

    def test_local_test_plan_mode(self):
        self.p.state["mode"]="plan"
        self.a.approve=Mock(return_value=True)
        self.a.local_test()
        self.a.approve.assert_not_called()
        self.tx.assert_not_called()
