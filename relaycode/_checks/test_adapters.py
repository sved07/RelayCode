import unittest, json, sys, subprocess
import test_recovery
from relaycode import adapters, coordination, quota, trials, reconcile, scheduler
from relaycode.swarm import Swarm
from relaycode.project import digest

SRC="""from dataclasses import dataclass
from datetime import date
@dataclass
class Book:
    title: str
    def to_dict(self): return {"custom":self.title}
@dataclass
class Loan:
    due: date
"""

class AdapterTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def test_blocked_resume(self):
        t=Swarm(self.a)
        raw="def connect(): return 1\n"
        (self.root/"db.py").write_text(raw)
        jobs={"db.py":dict(done=digest(raw),goal="database",needs=[],role="developer"),
              "models.py":dict(draft=SRC,base=None,exports=["Book","Loan","to_dict"],goal="model",needs=["db.py"],role="developer")}
        t.g=dict(state="paused",task="Library",jobs=jobs,approved=True,contract="serialize",examples=[],rules={},incremental=True)
        t.s.update(step=1,written=["db.py"],swarm_budget=40)
        meter=quota.Budget(t)
        for _ in range(7): meter.reserve()
        scope={"db.py":raw,"models.py":SRC}
        identity=reconcile.snapshot_id(trials.stamp(trials.capture(self.p)),scope,t.g)
        t.g["interface_work"]=dict(id=identity,steps=4,blocked="models.py",rejections={"old":2},changes={},scope=list(scope))
        t.save()
        t.command("resume")
        self.assertTrue((self.root/"models.py").exists(),self.log.getvalue())
        self.assertEqual(quota.usage(t),7)
        self.assertNotIn("interface_work",t.g)
        self.assertEqual(t.g["local_attempt"],1)
        self.tx.assert_not_called()
        result=subprocess.check_output([sys.executable,"-c","from models import *; import json; print(json.dumps([to_dict(Book('A')),to_dict(Loan(date(2026,1,1)))]))"],cwd=self.root)
        self.assertEqual(json.loads(result),[{"custom":"A"},{"due":"2026-01-01"}])
    def test_classification(self):
        import ast
        for kind,args in [("classmethod","cls"),("staticmethod","")]:
            tree=ast.parse(f"class Thing:\n @{kind}\n def to_dict({args}): return {{}}")
            self.assertEqual(adapters.methods(tree)["to_dict"],[("Thing",kind)])
    def test_ambiguous(self):
        for src in ["class X:\n def to_dict(self, x): return x","from another import to_dict\n"+SRC,"to_dict=None\n"+SRC]:
            self.assertIsNone(adapters.serializer(src))
    def test_extract(self):
        raw=SRC+"\ndef convert(item): return item.title"
        self.assertIn("def convert",adapters.additions(SRC,raw,["convert"]))
        with self.assertRaises(ValueError): adapters.additions(SRC,raw+"\nprint(2)",["convert"])
        with self.assertRaises(ValueError): adapters.additions(SRC,"def convert(self): return self",["convert"])
    def test_setup(self):
        t=Swarm(self.a)
        code=b"""import os,sqlite3
conn=sqlite3.connect(os.environ['APP_DB_PATH'])
conn.execute('create table records(id integer)')
def add(n): conn.execute('insert into records values (?)',(n,)); conn.commit()
def count(): return conn.execute('select count(*) from records').fetchone()[0]
"""
        files={"foo.py":code,"bar.py":code}
        t.g=dict(jobs=dict.fromkeys(files,{}),rules=dict(database="APP_DB_PATH"))
        rows=[dict(file=f,function="count",args=[],expect=1,setup=[dict(function="add",args=[3])]) for f in files]
        self.assertFalse(coordination.probe(t,files,list(files),rows))
        rows[0]["setup"][0]["args"]=["/etc/passwd"]
        with self.assertRaises(ValueError): scheduler.examples(rows,{})
    def test_pending(self):
        t=Swarm(self.a)
        t.g=dict(state="paused",jobs={"abc.py":{}},examples=[dict(file="abc.py")])
        t.command("verify")
        self.assertIn("Verification pending",self.log.getvalue())
        self.tx.assert_not_called()
