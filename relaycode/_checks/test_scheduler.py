"""Replay the finance scheduler with scripted generation and real local checks."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest
import test_recovery
from test_swarm import job,reply
from relaycode import scheduler,ui,trials
from relaycode.project import Project
from relaycode.__main__ import Agent
from relaycode.swarm import Swarm

JOBS=[job("contract.json"),job("db.py","contract.json"),job("models.py","contract.json"),
      job("validation.py","contract.json","models.py"),
      job("service.py","contract.json","db.py","validation.py","models.py"),
      job("cli.py","contract.json","service.py"),job("test_models.py","models.py"),
      job("test_validation.py","validation.py"),job("test_db.py","db.py","models.py"),
      job("test_service.py","service.py","db.py","models.py"),job("test_cli.py","cli.py","service.py","db.py"),
      job("README.md","cli.py","contract.json")]
CODE={
"db.py":"""import validation,sqlite3
from contextlib import closing
def init_db(path):
    with closing(sqlite3.connect(path)) as db:
        db.execute('create table if not exists ledger(value int)')
def post(path,value):
    with closing(sqlite3.connect(path)) as db:
        with db:
            return db.execute('insert into ledger values (?)',(value,)).lastrowid
""",
"models.py":"""from dataclasses import dataclass
import validation
@dataclass
class Transaction:
    value: int
    def check(self):
        return validation.amount(self.value)
""",
"validation.py":"""import models
def amount(value):
    if value<=0: raise ValueError('positive only')
    return value
""",
"service.py":"""import db,validation
def income(path,n): return db.post(path,validation.amount(n))
def expense(path,n): return db.post(path,-validation.amount(n))
""",
"cli.py":"""import sys
from validation import amount
if __name__=='__main__': print(amount(int(sys.argv[1])))
""",
"README.md":"# Ledger\n\nRun python3 cli.py 10.\n"
}
for name,expr in dict(models="models.Transaction(5).check()",validation="validation.amount(5)",
                      db="db.validation.amount(5)",service="service.validation.amount(5)",
                      cli="int(subprocess.check_output([sys.executable,'cli.py','5']))").items():
    CODE["test_"+name+".py"]=f"""import {name},sys,subprocess,unittest
class Cases(unittest.TestCase):
    def test_value(self): self.assertEqual({expr},5)
"""

class Scheduling(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def finance(self,interrupt=False):
        self.p.state.update(pending="",parallel=1,review_mode="local")
        self.a.learning=False
        calls=Counter()
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        dbfile=str(Path(self.tmp.name)/"db.sqlite")
        plan=dict(contract="Ledger API",jobs=JOBS,examples=[
            dict(file="models.py",function="Transaction",args=[10],expect="Transaction"),
            dict(file="validation.py",function="amount",args=[0],raises="ValueError"),
            dict(file="service.py",function="income",args=[dbfile,10],expect=1),
            dict(file="service.py",function="expense",args=[dbfile,5],expect=2)])
        def generate(provider,body):
            data=json.loads(body["messages"][-1]["content"])
            if "path" not in data:
                return reply(json.dumps(plan))
            f=data["path"]
            calls[f]+=1
            if f=="validation.py" and interrupt and calls[f]==1:
                raise KeyboardInterrupt
            return reply(CODE[f])
        self.tx.side_effect=generate
        t=Swarm(self.a)
        t.command("Build a Python CLI ledger and run 5 tests")
        if interrupt:
            self.assertEqual(t.g["state"],"paused")
            self.assertIn("draft",t.g["jobs"]["db.py"])
            self.assertIn("draft",t.g["jobs"]["models.py"])
            self.assertFalse((self.root/"db.py").exists())
            p=Project(self.root,self.home)
            self.addCleanup(p.db.close)
            t=Swarm(Agent(p,self.r,lambda _:True))
            t.a.learning=False
            t.command("resume")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.assertEqual(len(t.g["jobs"]),12)
        self.assertEqual(t.s["test_count"],5)
        self.assertEqual(calls["db.py"],1)
        self.assertEqual(calls["models.py"],1)
        self.assertEqual(calls["contract.json"],0)
        self.assertEqual(sum(calls.values()),11+interrupt)
        self.assertFalse(Path(dbfile).exists())
        self.assertEqual(json.loads((self.root/"contract.json").read_text())["contract"],"Ledger API")

    def test_sequential_graph(self):
        self.finance()

    def test_dependency_across_restart(self):
        self.finance(True)

    def test_missing_from_v14_feedback(self):
        self.p.state["swarm"]=dict(jobs={j["path"]:j.copy() for j in JOBS},state="paused")
        team=Swarm(self.a)
        jobs=team.g["jobs"]
        jobs["contract.json"]["done"]="old"
        jobs["db.py"]["feedback"]="ModuleNotFoundError: No module named 'validation'"
        _,priority=scheduler.scan(team)
        self.assertEqual(scheduler.ready(jobs,priority),["models.py"])

    def test_repeat_limit(self):
        j={}
        scheduler.repeat(j,"same")
        scheduler.repeat(j,"same")
        self.assertTrue(j["halted"])

    def test_prerequisite_order(self):
        jobs={"db.py":dict(needs=[],imports=["validation.py"]),"validation.py":dict(needs=[])}
        self.assertEqual(scheduler.order(jobs,jobs),["validation.py","db.py"])

    def test_test_counts(self):
        report=dict(count=75,ok=["x"]*41,errors=["x"]*52,skipped=[])
        self.assertIn("23/75 passed",ui.test_line(report))
        cases="""import unittest
class Cases(unittest.TestCase):
    def test_ok(self): pass
    def test_fail(self): self.fail()
    def test_error(self): raise ValueError
    @unittest.skip('example')
    def test_skip(self): pass
"""
        stats=trials.run(Swarm(self.a),{"test_it.py":cases.encode()},"Sample")
        self.assertEqual((len(stats["ok"]),stats["failures"],stats["runtime_errors"],stats["skips"]),(1,1,1,1))

    def test_external_path(self):
        with self.assertRaises(ValueError):
            scheduler.examples([dict(function="read",args=["/tmp/unsafe.txt"])],{})

    def test_local_imports(self):
        self.assertEqual(scheduler.imports("db.py","import sqlite3\nfrom validation import amount",{"validation.py":{}}),["validation.py"])

    def test_cycle_with_downstream_tests(self):
        from relaycode.swarm import validate
        graph=validate(self.p,dict(contract="API",jobs=[job("alpha.py","beta.py"),job("beta.py","alpha.py"),job("test_app.py","beta.py")]))
        self.assertEqual(len(graph),3)
        self.assertEqual(scheduler.ready(graph,set()),["alpha.py"])

    def test_idempotent_examples(self):
        cases=[dict(function="Transaction",file="models.py",args=[None,1],expect="Transaction"),
               dict(function="example",file="db.py",args=[{"path":"/tmp/db.sqlite"}],expect=1)]
        result=scheduler.examples(cases,{})
        self.assertEqual(result[0]["expect_type"],"Transaction")
        self.assertEqual(result,scheduler.examples(result,{}))
        self.assertNotIn("/tmp/db.sqlite",str(result))
