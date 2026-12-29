import json
import unittest
from urllib.error import HTTPError
import test_recovery
from test_swarm import job,reply
from relaycode.swarm import Swarm
from relaycode import coordination as c
from relaycode.budget import fit
from relaycode.patches import window,resolve
from relaycode.router import BIG

CASE=dict(file="validation.py",function="amount",args=[0],raises="ValueError")
VALID="""def amount(n):
    if n<=0: raise ValueError("positive only")
    return n
"""
TEST="""import unittest
from validation import amount
class Cases(unittest.TestCase):
    def test_zero(self):
        self.assertRaises(ValueError,amount,0)
"""

class Coordination(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_rules(self):
        with self.assertRaises(ValueError):
            c.rules(dict(examples=[CASE,dict(file="validation.py",function="amount",args=[0],expect=0)]),{"validation.py":{}})

    def test_assumptions(self):
        self.assertTrue(c.test_issues("self.assertEqual(repr(tx),'Transaction()')","Build a CLI","API",[]))
        self.assertFalse(c.test_issues("self.assertEqual(repr(tx),'Transaction()')","Specify repr","API",[]))
        self.assertTrue(c.test_issues("self.assertEqual(amount(0),0)","CLI","API",[CASE]))
        self.assertFalse(c.test_issues(TEST,"CLI","API",[CASE]))

    def test_extract(self):
        self.assertEqual(c.extract("app.py","Here’s the code\n```python\nx=1\n```\nDone."),"x=1\n")
        self.assertEqual(c.extract("README.md","```md\n# Usage\n```"),"# Usage\n")
        mixed="Intro\n```py\nx=1\n```\n```py\ny=1\n```"
        self.assertEqual(c.extract("app.py",mixed),mixed)

    def test_symbol_id(self):
        text="def add(a,b): return a-b"
        edit={"id":1,"new":"def add(a,b): return a+b"}
        self.assertIn("a+b",resolve(edit,text,*window(text,1)))
        with self.assertRaises(ValueError):
            resolve(dict(edit,id=9),text,*window(text,1))

    def test_model_413(self):
        data={"task":"Make tests","skills":"x"*1800,"dependencies":{"x":"y"*3300}}
        messages=[{"role":"system","content":"Worker"},{"role":"user","content":json.dumps(data)}]
        self.r.routes=[("groq",BIG)]
        self.tx.side_effect=[HTTPError("",413,"",{},None),reply("ok")]
        self.assertEqual(self.r.ask("code",messages,agent=False),"ok")
        first,second=[a.args[1] for a in self.tx.call_args_list]
        self.assertLess(len(str(second)),len(str(first)))
        self.assertEqual(json.loads(second["messages"][1]["content"])["task"],data["task"])
        self.assertLess(second["max_completion_tokens"],first["max_completion_tokens"])

    def test_protected_task(self):
        data=dict(task="finance",rules={"amount":"positive"},dependencies={"x":"y"*20000})
        msg=[{"content":"work"},{"content":json.dumps(data)}]
        reduced=json.loads(fit(msg,"groq")[1]["content"])
        self.assertEqual(reduced["rules"],data["rules"])
        self.assertLess(len(str(reduced)),2000)

    def test_mismatched_worker(self):
        self.p.state.update(pending="",review_mode="local")
        team=Swarm(self.a)
        self.a.learning=False
        plan=dict(contract="amount(n) returns a positive value",rules={"amount":"positive only"},
            examples=[CASE],jobs=[job("contract.py"),job("validation.py","contract.py"),
              job("test_validation.py","validation.py"),job("test_contract.py","contract.py")])
        seen=[]
        def transport(provider,body):
            obj=json.loads(body["messages"][-1]["content"])
            if "path" not in obj:
                return reply(json.dumps(plan))
            self.assertEqual(obj["rules"],plan["rules"])
            seen.append(obj["path"])
            if obj["path"]=="validation.py":
                self.assertFalse((self.root/"validation.py").exists())
                return reply(VALID if obj["feedback"] else "def amount(n): return n")
            self.assertEqual((self.root/"validation.py").read_text().strip(),VALID.strip())
            return reply(TEST if obj["feedback"] else TEST.replace("self.assertRaises(ValueError,amount,0)","self.assertEqual(amount(0),0)"))
        self.tx.side_effect=transport
        team.command("Build a Python validation library and run tests")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(seen,["validation.py"]*2+["test_validation.py"]*2)
        self.assertEqual(self.p.state["test_count"],1)
        self.assertEqual(team.g["checked"],["validation.py"])

    def test_legacy_audit(self):
        self.p.state.update(swarm={"state":"paused","jobs":{"test_models.py":{"done":"x"}},"task":"Build CLI"})
        p=self.root/"test_models.py"
        p.write_text("self.assertEqual(repr(row),'Salary')")
        previous=p.read_bytes()
        Swarm(self.a).command("audit")
        self.assertIn("exact repr is unspecified",self.log.getvalue())
        self.tx.assert_not_called()
        self.assertEqual(previous,p.read_bytes())

    def test_rule_on_paused_swarm(self):
        self.p.state.update(swarm={"state":"paused","jobs":{},"task":"Build a CLI"})
        team=Swarm(self.a)
        team.command("rule csv_header=date,amount,category")
        self.assertEqual(team.g["rules"]["csv_header"],"date,amount,category")
        self.tx.assert_not_called()
