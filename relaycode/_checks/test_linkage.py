"""Broken caller, data class and storage layer. Exercise real Python and SQLite."""
from concurrent.futures import ThreadPoolExecutor
import unittest,json
from unittest.mock import patch
import test_recovery
from test_swarm import reply
from relaycode import linkage, coordination, reconcile, scheduler, quota
from relaycode.swarm import Swarm
from relaycode.project import Project,digest
from relaycode.__main__ import Agent

MODELS="""from dataclasses import dataclass
@dataclass
class Summary:
    income: int
    expense: int
    balance: int
"""
DB="""from models import Summary
import sqlite3
from contextlib import closing
def init_db(db_path):
    with closing(sqlite3.connect(db_path)) as con:
        con.execute("CREATE TABLE ledger(v INTEGER)")
def add(db_path,value):
    with closing(sqlite3.connect(db_path)) as con, con:
        return con.execute("INSERT INTO ledger VALUES (?)",(value,)).lastrowid
def get_monthly_summary(db_path,year,month) -> Summary:
    with closing(sqlite3.connect(db_path)) as con:
        income,expense=con.execute("SELECT SUM(max(v,0)),SUM(max(-v,0)) FROM ledger").fetchone()
    per_category={}
    return Summary(year=year,month=month,income=income,expense=expense,balance=income-expense,per_category=per_category)
def export_csv(path,*,start=None): return start
"""
SERVICE="""from db import add,get_monthly_summary
def income(path,value): return add(path,value)
def expense(path,value): return add(path,-value)
def monthly_summary(path,year,month):
    income,expense,balance=get_monthly_summary(path,year,month)
    return dict(income=income,expense=expense,balance=balance)
"""
CASES=[dict(file="service.py",function=fn,args=["/tmp/db.sqlite",*args],expect=expect)
       for fn,args,expect in [("income",[1000],1),("expense",[50],2),
                               ("monthly_summary",[2023,1],dict(income=1000,expense=50,balance=950))]]

class Linkage(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def team(self):
        t=Swarm(self.a)
        self.p.state.update(written=["models.py","db.py"],step=2,mode="code")
        jobs={}
        for name,text in [("models.py",MODELS),("db.py",DB)]:
            (self.root/name).write_text(text)
            jobs[name]=dict(done=digest(text),needs=[] if name=="models.py" else ["models.py"])
        jobs["service.py"]=dict(draft=SERVICE,base=None,needs=["db.py","models.py"],rejected=17)
        t.g=dict(jobs=jobs,task="Monthly summary",examples=CASES,contract="Return income, expense and balance")
        t.save()
        return t

    def test_combined_repair(self):
        t=self.team()
        self.assertEqual(coordination.gate(t),[])
        self.assertEqual(t.g["attempt"],1)
        self.assertIn("done",t.g["jobs"]["service.py"])
        self.assertNotIn("year=year",(self.root/"db.py").read_text())
        self.assertEqual((self.root/"models.py").read_text(),MODELS)
        self.tx.assert_not_called()

    def test_rollback(self):
        t=self.team()
        real=self.p.tool
        def fail(op,approve):
            if op["path"]=="service.py": raise OSError("disk failure")
            return real(op,approve)
        with patch.object(self.p,"tool",fail),self.assertRaises(OSError):
            coordination.gate(t)
        self.assertEqual((self.root/"db.py").read_text(),DB)
        self.assertFalse((self.root/"service.py").exists())
        self.assertIn("draft",t.g["jobs"]["service.py"])
        self.assertNotIn("joint_write",t.g)

    def test_decline_second(self):
        t=self.team()
        t.a.approve=lambda q,shell=False: shell or "service.py" not in q
        with self.assertRaisesRegex(ValueError,"declined"): coordination.gate(t)
        self.assertEqual((self.root/"db.py").read_text(),DB)
        self.assertFalse((self.root/"service.py").exists())

    def test_migration(self):
        t=self.team()
        j=t.g["jobs"]["service.py"]
        j.pop("draft")
        j.update(halted=True,feedback="Summary.__init__() got an unexpected keyword argument 'year'")
        reconcile.migrate(t)
        self.assertFalse(j["halted"])
        j["halted"]=True
        reconcile.migrate(t)
        self.assertTrue(j["halted"])

    def test_wrong_keyword_and_missing_api(self):
        t=self.team()
        j=t.g["jobs"]["service.py"]
        j["draft"]+="\nimport db\ndef export(path): return db.export_csv(path,category='food')\ndef save(): return db.set_budget(4)\n"
        correct="def export(path): return db.export_csv(path)\ndef save(): return 4"
        def generate(provider,body):
            data=json.loads(body["messages"][-1]["content"])
            self.assertIn("set_budget",data["failure"])
            self.assertIn("category",data["failure"])
            old=data["files"]["service.py"].split("import db\n")[-1]
            return reply(json.dumps(dict(reason="Use available API",edits=[dict(path="service.py",old=old,new=correct)])))
        self.tx.side_effect=generate
        self.assertEqual(coordination.gate(t),[])
        self.assertEqual(self.tx.call_count,1)
        self.assertIn(correct,(self.root/"service.py").read_text())

    def test_failed_example(self):
        t=self.team()
        t.g["examples"]=CASES[:-1]+[dict(CASES[-1],expect=0)]
        self.tx.return_value=reply('{"reason":"uncertain","edits":[]}')
        with self.assertRaises(ValueError): coordination.gate(t)
        self.assertEqual((self.root/"db.py").read_text(),DB)
        self.assertFalse((self.root/"service.py").exists())

    def test_nontrivial_arguments(self):
        issues,changes=linkage.inspect_files({"models.py":MODELS,"db.py":DB.replace("year=year","year=compute()")})
        self.assertTrue(issues)
        self.assertFalse(changes)

    def test_iterable(self):
        m=MODELS+"    def __iter__(self): return iter((self.income,self.expense,self.balance))\n"
        issues,changes=linkage.inspect_files({"models.py":m,"db.py":DB,"service.py":SERVICE})
        self.assertNotIn("service.py",changes)

    def test_flat_alias(self):
        t=self.team()
        self.assertEqual(scheduler.flat_imports(t,"service.py","from . import db as data, models"),"import db as data, models")

    def test_explicit_constructor(self):
        issues,_=linkage.inspect_files({"a.py":"class Result:\n def __init__(self,x): pass",
            "b.py":"import a as lib\nlib.Result(wrong=2)"})
        self.assertTrue(any("wrong" in msg for msg in issues))

    def test_persistent_budget(self):
        t=self.team()
        t.command("budget 3")
        budget=quota.Budget(t)
        t.save()
        def run(_):
            try: budget.reserve()
            except quota.Exhausted: return 0
            return 1
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(run,range(12))),3)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t2=Swarm(Agent(p,self.r,lambda _:True))
        self.assertEqual(quota.usage(t2),3)
        with self.assertRaises(quota.Exhausted): quota.Budget(t2).reserve()

    def test_typo(self):
        t=self.team()
        t.g["jobs"]["service.py"]["halted"]=True
        t.command("retry sertice.py")
        self.assertIn("Did you mean /swarm retry service.py?",self.log.getvalue())

    def test_budget_stops_generation_and_resumes(self):
        from test_swarm import job
        self.p.state.update(pending="",review_mode="local",parallel=1)
        plan=dict(contract="one file",jobs=[job("thing.py")])
        self.tx.side_effect=[reply(json.dumps(plan)),reply("def thing(): return 4")]
        t=Swarm(self.a)
        t.command("budget 1")
        t.command("write a helper")
        self.assertEqual(t.g["state"],"paused")
        self.assertEqual(self.tx.call_count,1)
        self.assertEqual(quota.usage(t),1)
        t.command("resume")
        self.assertEqual(self.tx.call_count,1)
        t.command("budget 2")
        t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.assertEqual(quota.usage(t),2)
        self.assertIsNone(t.r.budget)

    def test_restart_mid_write(self):
        t=self.team()
        candidate=DB+"# changed"
        t.g["joint_write"]=dict(undo=[],files={"db.py":dict(before=DB,after=digest(candidate))})
        t.save()
        (self.root/"db.py").write_text(candidate)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t2=Swarm(Agent(p,self.r,lambda _:True))
        t2.command("status")
        self.assertEqual((self.root/"db.py").read_text(),DB)
        self.assertNotIn("joint_write",t2.g)
