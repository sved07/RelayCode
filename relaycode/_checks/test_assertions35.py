import unittest
import test_fixture34 as old
from relaycode import assertions as a,coordination,fixtures,quota
from relaycode.project import Project
from relaycode.swarm import Swarm
from relaycode.__main__ import Agent

class Compare(unittest.TestCase):
    def test_exact_nested(self):
        case=dict(expect={"rows":[{"n":1}]})
        for value in [True,"1",1.0,0]:
            self.assertIn("$.rows[0].n",a.mismatch(case,{"rows":[{"n":value}]}))
        self.assertTrue(a.mismatch(case,{"rows":[{"n":1,"extra":0}]}))
        self.assertFalse(a.mismatch(case,{"rows":[{"n":1}]}))
    def test_subset(self):
        case=dict(match="contains",expect={"rows":[{"n":1}]})
        self.assertFalse(a.mismatch(case,{"rows":[{"n":1,"other":2}],"total":1}))
        for v in [[],[{}],[{"n":2}],[{"n":1},{"n":2}]]:
            self.assertTrue(a.mismatch(case,{"rows":v}))
    def test_allow(self):
        case=dict(match="allow",expect={"id":1},extra_fields={"date":"date","returned":"null"})
        self.assertFalse(a.mismatch(case,dict(id=1,date="2024-02-29",returned=None)))
        for value in [dict(date="2025-02-29"),dict(returned=False),dict(secret="data")]:
            self.assertTrue(a.mismatch(case,dict(id=1,**value)))
        self.assertTrue(a.mismatch(case,dict(date="2024-02-29")))
        self.assertTrue(a.mismatch(case,dict(id=2)))
    def test_schema(self):
        case=dict(match="schema",expect={"id":"int","tags":"list"})
        self.assertFalse(a.mismatch(case,dict(id=2,tags=[],other=2)))
        self.assertTrue(a.mismatch(case,dict(id=True,tags=[])))
        self.assertTrue(a.mismatch(case,dict(id=2)))
    def test_predicates(self):
        for op,x in [("ge",2),("gt",3),("lt",1),("le",2)]:
            case=dict(match="predicate",expect=dict(op=op,value=2))
            self.assertFalse(a.mismatch(case,x))
            self.assertTrue(a.mismatch(case,True))
        self.assertTrue(a.mismatch(dict(match="predicate",expect=dict(op="nonempty")),[]))
    def test_invalid(self):
        for case in [dict(match="allow",expect={"id":1},extra_fields={"id":"str"}),
                     dict(match="schema",expect={"x":"code"}),dict(match="predicate",expect=dict(op="eval")),
                     dict(match="contains",raises="ValueError"),dict(match="contains",expect={}),
                     dict(match="reference",expect="@ref/missing"),dict(match="unknown")]:
            with self.assertRaises(ValueError):a.validate(case)
    def test_static(self):
        case=dict(function="make",args=[],expect={"id":1},match="allow",extra_fields={"data":"null"})
        raw="self.assertEqual(make(),{'id':1,'data':None})"
        self.assertFalse(coordination.test_issues(raw,"","",[case]))
        self.assertTrue(coordination.test_issues(raw.replace("1","2"),"","",[case]))

class Integration(unittest.TestCase):
    setUp=old.FixtureTests.setUp
    team=old.FixtureTests.team
    def test_reopen(self):
        t=self.team()
        work=t.g["interface_work"]
        work.update(runtime="AssertionError: Outcome disagrees with example for checkout_book",fixture34=True)
        service=old.SERVICE.replace("loan_id=1","loan_id=1,checkout_date='2026-12-27',return_date=None")
        work["changes"]["service.py"]=service
        t.save()
        t.command("preflight")
        self.assertIn("unexpected fields checkout_date, return_date",self.log.getvalue())
        t.command("match 2 allow checkout_date:date return_date:null")
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        t.command("preflight")
        self.assertIn("Preflight passed",self.log.getvalue(),self.log.getvalue())
        self.assertFalse((self.root/"service.py").exists())
        t.command("resume")
        self.assertIn("Interface checks passed",self.log.getvalue(),self.log.getvalue())
        self.assertEqual((self.root/"service.py").read_text(),service)
        self.assertEqual(quota.usage(t),32)
        self.tx.assert_not_called()
    def test_stale(self):
        t=self.team()
        (self.root/"db.py").write_text(old.DB+"# changed")
        t.command("match 2 contains")
        self.assertNotIn("match",t.g["examples"][1])
    def test_reset(self):
        t=self.team()
        t.command("match 2 contains")
        t.command("match 2 exact")
        self.assertEqual(t.g["examples"][1]["match"],"exact")
        self.assertNotIn("match",t.g["examples"][0])
    def test_reference(self):
        t=self.team()
        row=dict(file="service.py",function="use",args=["@ref/item.id"],setup=[dict(function="create",args=[],save="item")],match="reference",expect="@ref/item.id")
        for val in ("i","i+1"):
            src="def create(): return {'id':42}\ndef use(i): return "+val
            err=coordination.probe(t,{"service.py":src.encode()},["service.py"],[row])
            self.assertEqual(bool(err),val!="i")
