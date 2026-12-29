import io
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from relaycode.terminal import assemble
from relaycode.router import BIG, SMALL, Router
from test_recovery import Recovery as BaseCase
from test_recovery import SOURCE, TESTS, native

class Features(unittest.TestCase):
    setUp = BaseCase.setUp

    def test_partial_call(self):
        lines=[]
        for name,fragment,finish in [("read",'{"pa',None),("",'th":"x"}',"tool_calls")]:
            event={"choices":[{"delta":{"tool_calls":[{"index":0,"function":{
                "name":name,"arguments":fragment}}]},"finish_reason":finish}]}
            lines.append(b"data: "+json.dumps(event).encode())
        self.assertRaises(ValueError,assemble,lines[:1])
        self.assertEqual(assemble(lines)["choices"][0]["message"]["tool_calls"][0]
                         ["function"]["arguments"],'{"path":"x"}')

    def test_stream_no_reasoning(self):
        event={"choices":[{"delta":{"reasoning":"secret","content":"ok"},"finish_reason":"stop"}]}
        self.assertNotIn("secret",str(assemble([b"data: "+json.dumps(event).encode()])))

    def test_model_limit(self):
        self.r.routes=[("groq",BIG),("groq",SMALL)]
        err={"error":{"code":"model_rate_limit_exceeded"}}
        self.tx.side_effect=[HTTPError("",429,"",{"Retry-After":"75"},io.BytesIO(json.dumps(err).encode())),
                             native("list")]
        self.r.ask("code",self.a.context())
        self.assertTrue(self.r.wait("groq",BIG))
        self.assertFalse(self.r.wait("groq",SMALL))
        self.assertEqual(self.tx.call_count,2)

    def test_profile(self):
        f=self.root/"x.py"
        approve=Mock(return_value=True)
        self.p.permissions="remember"
        for val in ["a","a","b"]:
            f.write_text(val)
            self.p.tool({"action":"read","path":"x.py"},approve)
        self.assertEqual(approve.call_count,2)
        self.p.tool({"action":"read","path":"x.py","offset":1},approve)
        self.assertEqual(approve.call_count,3)

    def test_skill_proposal(self):
        (self.root/"linked_list.py").write_text(SOURCE)
        (self.root/"test_linked_list.py").write_text(TESTS)
        self.tx.return_value=native("done",text="Tests passed")
        self.a.work()
        self.assertEqual(self.tx.call_count,1)
        self.assertIn("verify-python-unittest",self.a.skill_files())

    def test_task_order(self):
        self.r.routes=[("groq",BIG),("groq",SMALL)]
        self.r.task="fix typo"
        self.assertEqual(self.r.ordered("code")[0][1],SMALL)
        self.assertEqual(self.r.ordered("plan")[0][1],BIG)
        self.r.preferred["code"]=("groq",BIG)
        self.assertEqual(self.r.ordered("code")[0][1],BIG)

    def test_trim(self):
        self.p.state["history"]=[{"action":"read","path":"x","result":"old"},
                                 {"action":"read","path":"x","result":"new"}]
        self.assertEqual(len(json.loads(self.a.context()[1]["content"])["recent"]),1)


    def test_buffer_retry(self):
        self.tx.side_effect=[ValueError("interrupted"),native("list")]
        self.r.ask("code",self.a.context())
        self.assertEqual(self.tx.call_count,2)
        self.assertNotIn("stream",self.tx.call_args.args[1])

    def test_final_alias(self):
        from relaycode.actions import decode
        self.assertEqual(decode('{"action":"finish","summary":"ok"}'),dict(action="done",text="ok"))
        with self.assertRaises(ValueError):
            decode('{"answer":"ok","argv":["ls"]}')

    def test_missing_cli(self):
        from relaycode.verification import outstanding
        self.p.state["task"]="Build a Python command-line tool"
        self.assertIn("entry point missing",outstanding(self.p,""))

    def test_minimum(self):
        from relaycode.verification import outstanding, snapshot
        self.p.state.update(task="Write at least 10 unit tests",test_count=3)
        self.p.state["tested"]=snapshot(self.p)
        self.assertIn("count unverified",outstanding(self.p,""))

    def test_post_test_invalid(self):
        (self.root/"linked_list.py").write_text(SOURCE)
        (self.root/"test_linked_list.py").write_text(TESTS)
        self.a.local_test()
        self.tx.return_value={"choices":[{"message":{"content":"{}"}}]}
        self.a.work()
        self.assertEqual(self.tx.call_count,1)
        self.assertIn("Local evidence",self.log.getvalue())
        self.assertTrue(self.p.state["pending"])

    def test_block_known_delete(self):
        (self.root/"tasks.json").write_text("keep")
        (self.root/"test_task_manager.py").write_text("DATA_FILE.unlink()")
        with self.assertRaisesRegex(ValueError,"Isolate"):
            self.p.tool(dict(action="run",argv=["python3","-m","unittest"]),lambda _:True)
        self.assertEqual((self.root/"tasks.json").read_text(),"keep")
del BaseCase
