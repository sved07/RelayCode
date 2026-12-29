"""Offline regression cases for model formatting failures and interrupted repair."""
import json
import unittest
import test_linkage
from relaycode import focused,patches,coordination,quota
from relaycode.swarm import Swarm
from relaycode.project import Project,digest
from relaycode.__main__ import Agent
from test_swarm import reply

BAD='{"reason":"fix","edits":[{"path":"service.py","new":"print("Hello")"}]}'
WRONG=json.dumps(dict(reason="wrong target",edits=[dict(path="service.py",id=1,new="def unrelated(): pass")]))
EXTRA="""
from db import get_budget, set_budget, export_csv
def export(path,category):
    return export_csv(path,category=category)
"""
FIXED="""
from db import export_csv
import sqlite3
from contextlib import closing
def set_budget(path,category,amount):
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS budget(k TEXT PRIMARY KEY,v INTEGER)")
        con.execute("REPLACE INTO budget VALUES (?,?)",(category,amount))
def get_budget(path,category):
    with closing(sqlite3.connect(path)) as con:
        return con.execute("SELECT v FROM budget WHERE k=?",(category,)).fetchone()[0]
def export(path,category):
    import csv,io
    out=io.StringIO()
    with closing(sqlite3.connect(path)) as con:
        rows=con.execute("SELECT k,v FROM budget WHERE k=?",(category,))
        csv.writer(out,lineterminator="\\n").writerows(rows)
    return out.getvalue()
"""
class Focus(unittest.TestCase):
    setUp=test_linkage.Linkage.setUp
    team=test_linkage.Linkage.team

    def staged(self):
        t=self.team()
        t.g["jobs"]["service.py"]["draft"]+=EXTRA
        t.g["examples"]=test_linkage.CASES+[
           dict(file="service.py",function="set_budget",args=["a.db","Food",45],expect=None),
           dict(file="service.py",function="get_budget",args=["a.db","Food"],expect=45),
           dict(file="service.py",function="export",args=["a.db","Food"],expect="Food,45\n"),
           dict(file="service.py",function="export",args=["a.db","Travel"],expect="")]
        t.save()
        return t

    def test_malformed_then_plain(self):
        t=self.staged()
        def respond(provider,body):
            obj=json.loads(body["messages"][-1]["content"])
            self.assertEqual(obj["target"],"service.py")
            if "previous_error" not in obj: return reply(BAD)
            text=obj["files"]["service.py"].replace(EXTRA,FIXED)
            return reply("```python\n"+text+"\n```")
        self.tx.side_effect=respond
        self.assertEqual(coordination.gate(t),[])
        self.assertEqual(self.tx.call_count,2)
        self.assertNotIn("interface_work",t.g)

    def test_two_bad_pause_even_after_restart(self):
        t=self.staged()
        self.tx.side_effect=[reply(WRONG),reply(BAD)]
        with self.assertRaisesRegex(ValueError,"Two rejected"): coordination.gate(t)
        self.assertFalse((self.root/"service.py").exists())
        self.assertEqual((self.root/"db.py").read_text(),test_linkage.DB)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        with self.assertRaisesRegex(ValueError,"Two rejected"): coordination.gate(t)
        self.assertEqual(self.tx.call_count,2)
        self.assertIn("db.py",t.g["interface_work"]["changes"])

    def test_budget_interrupt(self):
        t=self.staged()
        t.s["swarm_budget"]=1
        self.r.budget=quota.Budget(t)
        self.tx.side_effect=[reply(WRONG)]
        with self.assertRaises(quota.Exhausted): coordination.gate(t)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        self.assertEqual(quota.usage(t),1)
        t.command("budget 2")
        self.r.budget=quota.Budget(t)
        partial=t.g["interface_work"]["changes"]["service.py"]
        self.tx.side_effect=[reply(partial.replace(EXTRA,FIXED))]
        coordination.gate(t)
        self.assertEqual(quota.usage(t),2)
        self.assertIn("done",t.g["jobs"]["service.py"])

    def test_search(self):
        text="def price(q): return q*3\n"
        raw="<<<<<<< SEARCH\nreturn q*3\n=======\nreturn q*4\n>>>>>>> REPLACE"
        self.assertIn("q*4",focused.parse(raw,"p.py",text,*patches.window(text,1)))

    def test_preserve_decorator_and_signature(self):
        text="@cache\ndef price(q: int) -> int:\n    return q*3\n"
        new=focused.parse("@cache\ndef price(q): return q*4","p.py",text,*patches.window(text,2))
        self.assertEqual(new.count("@cache"),1)
        self.assertIn("q: int",new)
        self.assertIn("q * 4",new)

    def test_unexpected_decorator(self):
        text="def price(q): return q*3\n"
        with self.assertRaises(ValueError):
            focused.parse("@invalid\ndef price(q): return 3","p.py",text,*patches.window(text,1))

    def test_snippet_does_not_replace_other_functions(self):
        text="def first(a): return a\ndef second(b): return b"
        new=focused.parse("def first(a): return a*2","p.py",text,*patches.window(text,1),True)
        self.assertIn("def second(b): return b",new)

    def test_no_foreign_path(self):
        text="def f(a): return a\n"
        obj=dict(reason="wrong",edits=[dict(path="test_f.py",old="return a",new="return 2")])
        with self.assertRaises(ValueError): focused.parse(json.dumps(obj),"f.py",text,*patches.window(text,1))

    def test_no_stubs(self):
        text="def f(a): return a\n"
        for raw in ["def f(a): pass","def f(a): ...","def f(a): raise NotImplementedError"]:
            with self.assertRaises(ValueError): focused.parse(raw,"f.py",text,*patches.window(text,1),True)

    def test_applied_definition_and_staged_file(self):
        t=self.staged()
        db=test_linkage.DB.replace("per_category=per_category","per_category=dict(per_category)")
        (self.root/"db.py").write_text(db)
        t.g["jobs"]["db.py"]["done"]=digest(db)
        def respond(provider,body):
            obj=json.loads(body["messages"][-1]["content"])
            if obj["target"]=="db.py":
                return reply("def get_monthly_summary"+db.split("def get_monthly_summary")[1].split("return Summary")[0]+"return Summary(income,expense,income-expense)")
            return reply(obj["files"]["service.py"].replace(EXTRA,FIXED))
        self.tx.side_effect=respond
        coordination.gate(t)
        self.assertEqual(self.tx.call_count,2)
        self.assertIn("done",t.g["jobs"]["service.py"])

    def test_fresh_shipping_project(self):
        from test_swarm import job
        self.p.state.update(pending="",parallel=1,review_mode="local")
        self.a.learning=False
        team=Swarm(self.a)
        files={"rates.py":"def rate(weight,*,zone): return weight*zone\n",
               "shipping.py":"from rates import rate\ndef quote(weight,region): return rate(weight,region=region)\n",
               "test_shipping.py":"""import unittest
from shipping import quote
class TestShipping(unittest.TestCase):
    def test_quote(self): self.assertEqual(quote(7,3),21)
    def test_empty(self): self.assertEqual(quote(0,3),0)
"""}
        plan=dict(contract="quote(weight, region) returns the zone rate",jobs=[
            job("rates.py"),job("shipping.py","rates.py"),job("test_shipping.py","shipping.py")],
            examples=[dict(file="shipping.py",function="quote",args=[3,4],expect=12)])
        attempted=[]
        def simulate(provider,body):
            obj=json.loads(body["messages"][-1]["content"])
            if "target" in obj:
                attempted.append(obj["target"])
                return reply(WRONG if len(attempted)==1 else
                    "def quote(weight,region): return rate(weight,zone=region)")
            if "path" in obj: return reply(files[obj["path"]])
            return reply(json.dumps(plan))
        self.tx.side_effect=simulate
        team.command("Build shipping rate calculations and run 2 tests.")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(attempted,["shipping.py","shipping.py"])
        self.assertEqual(team.s["test_count"],2)
        self.assertEqual((self.root/"rates.py").read_text(),files["rates.py"])

    def test_unittest_debugger_fallback(self):
        import test_repair
        team=test_repair.RecoveryTests.prepare(self)
        self.r.ask.side_effect=[BAD,"def add(a,b): return a+b"]
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(self.r.ask.call_count,2)
        self.assertEqual((self.root/"test_calc.py").read_text(),test_repair.TEST)
