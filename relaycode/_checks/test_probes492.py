import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import test_recovery
from relaycode import probes
from relaycode.router import BIG,SMALL,KEYS,Router
from test_recovery import plain

N=("nvidia","nvidia/nemotron-3.5-super-vl-120b-a12b")
G=("openrouter","google/gemma-4-26b-a4b-it:free")
A=("groq",BIG)
B=("groq",SMALL)


class Diagnostics(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def loop(self,*commands):
        with patch("builtins.input",side_effect=[*commands,"/exit"]):
            self.a.loop()

    def test_stable(self):
        self.r.routes=[A,B,N]
        self.loop("/model 2","/models","/model 1")
        self.assertEqual(self.r.preferred["code"],A)
        self.r.routes=[N,B]
        self.assertEqual(probes.select(self.r,"3"),N)
        with self.assertRaises(ValueError):probes.select(self.r,"1")

    def test_names(self):
        self.r.routes=[A,N,("nvidia",BIG)]
        self.assertEqual(probes.select(self.r,N[1]),N)
        self.assertEqual(probes.select(self.r,"groq "+BIG),A)
        with self.assertRaisesRegex(ValueError,"Ambiguous"):probes.select(self.r,BIG)
        self.loop("/model "+N[1],"/model missing")
        self.assertEqual(self.r.preferred["code"],N)
        self.assertIn("Preference unchanged",self.log.getvalue())

    def test_alias(self):
        self.r.routes=[A,B]
        self.loop("/models 2")
        self.assertEqual(self.r.preferred["code"],B)

    def test_404(self):
        self.r.nvidia_free=True
        self.r.routes=[N,A]
        self.r.preferred["code"]=N
        self.tx.side_effect=[HTTPError("",404,"gone",{},None),plain("ok"),plain("ok")]
        for _ in range(2):self.r.ask("code",[dict(role="user",content="question")],agent=False)
        self.assertEqual([c.args[0] for c in self.tx.call_args_list],["nvidia","groq","groq"])
        self.assertGreater(self.r.wait(*N),890)
        self.assertIn("404",probes.status(self.r,N))
        self.assertEqual(probes.status(self.r,A),"verified")

    def test_503(self):
        self.r.routes=[A,B]
        self.tx.side_effect=[HTTPError("",503,"busy",{"Retry-After":"85"},None),plain("ok")]
        self.r.ask("code",[dict(role="user",content="question")],agent=False)
        self.assertGreater(self.r.wait(*A),80)
        self.assertFalse(self.r.wait(*B))
        self.assertEqual(self.r.child().health[A],self.r.health[A])

    def test_direct_only(self):
        self.r.routes=[A,B]
        self.tx.side_effect=HTTPError("",404,"gone",{},None)
        self.assertFalse(probes.run(self.r,"1"))
        self.assertEqual(self.tx.call_count,1)
        self.assertFalse(probes.run(self.r,"1"))
        self.assertEqual(self.tx.call_count,1)
        self.assertFalse(self.r.preferred)

    def test_probe_no_project(self):
        self.tx.return_value=dict(plain("OK"),usage=dict(total_tokens=9))
        before=self.p.notes.read_bytes()
        self.loop("/probe groq")
        body=self.tx.call_args.args[1]
        self.assertNotIn("tools",body)
        self.assertNotIn(self.p.state["task"],str(body))
        self.assertFalse(body["stream"])
        self.assertEqual((self.r.requests,self.r.tokens),(1,9))
        self.assertEqual(before,self.p.notes.read_bytes())

    def test_gemma_via_openrouter(self):
        self.tx.return_value={"data":[{"id":G[1],"pricing":dict(prompt=0,completion=0)}]}
        with patch.dict(os.environ,{KEYS["openrouter"]:"dummy"}):
            self.r.refresh(only="openrouter")
        self.assertEqual(self.r.active(),[G])
        self.tx.return_value=plain([dict(type="text",text="OK")])
        self.assertTrue(probes.run(self.r,"openrouter"))
        self.assertEqual(self.tx.call_args.args[0],"openrouter")

    def test_history(self):
        self.r.routes=[A]
        self.tx.side_effect=[HTTPError("",404,"gone",{},None),plain("OK")]
        self.assertFalse(probes.run(self.r,"1"))
        self.r.cooldown.clear()
        self.assertTrue(probes.run(self.r,"1"))
        self.r.limits()
        self.assertIn("verified • failures 1",self.log.getvalue())
        self.assertEqual(self.r.requests,2)

    def test_worker_failures(self):
        child=self.r.child()
        child.routes=[A,B]
        self.tx.side_effect=[HTTPError("",503,"busy",{},None),plain("OK")]
        self.assertEqual(child.ask("code",[dict(role="user",content="question")],agent=False),"OK")
        self.assertEqual(self.r.failed_attempts,{A:1})

    def test_quota(self):
        self.r.routes=[A,B]
        self.tx.side_effect=HTTPError("",429,"limit",{},None)
        self.assertFalse(probes.run(self.r,"all"))
        self.assertEqual(self.tx.call_count,1)
        self.assertEqual(self.r.failed_attempts,{A:1})
        self.assertIn("1 skipped",self.log.getvalue())

    def test_invalid(self):
        for reply in (plain(""),plain("something else"),{},dict(choices=[dict(message=dict(content="OK"),finish_reason="length")])):
            self.tx.return_value=reply
            self.assertFalse(probes.run(self.r,"groq"))
            self.assertNotEqual(probes.status(self.r,A),"verified")

    def test_plain(self):
        self.tx.return_value=plain("Plain text")
        self.loop("/ask Hello","Explain binary search. Do not modify files or execute commands.")
        self.assertEqual(self.tx.call_count,2)
        self.assertNotIn("tools",self.tx.call_args.args[1])
        self.assertEqual(self.p.state["task"],test_recovery.TASK)
        self.assertIn("Plain text",self.log.getvalue())

    def test_openrouter(self):
        self.r.routes=[("openrouter",BIG+":free")]
        self.tx.return_value=plain("OK")
        self.assertTrue(probes.run(self.r,"all"))
        self.assertEqual(self.tx.call_args.args[1]["provider"]["max_price"],dict(prompt=0,completion=0))
