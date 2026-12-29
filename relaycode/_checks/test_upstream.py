"""Real temporary SQLite probes with offline worker replies."""
import unittest
from unittest.mock import patch
import test_scheduler
import test_recovery
from relaycode import upstream,contracts,scheduler,coordination
from relaycode.swarm import Swarm
from relaycode.project import Project,digest
from relaycode.__main__ import Agent

SQL='sqlite3.OperationalError: near "transaction": syntax error'
TRACE='File "/private./db.py", line 49, in init_db\n'+SQL
BROKEN=test_scheduler.CODE["db.py"].replace("import validation,sqlite3","import sqlite3").replace("ledger","transaction")

class Recovery(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    finance=test_scheduler.Scheduling.finance

    def saved(self):
        t=Swarm(self.a)
        (self.root/"db.py").write_text(BROKEN)
        t.g=dict(task="ledger",jobs={"db.py":dict(done=digest(BROKEN),needs=[]),
                "service.py":dict(feedback=TRACE,halted=True,same_error=2,needs=["db.py"])})
        t.save()
        return t

    def test_saved_macos_trace(self):
        t=self.saved()
        upstream.recover(t)
        self.assertIn("[transaction]",(self.root/"db.py").read_text())
        self.assertNotIn("halted",t.g["jobs"]["service.py"])
        self.assertEqual(t.g["attempt"],1)
        self.tx.assert_not_called()

    def test_decline_preserves_pending_edit_across_restart(self):
        t=self.saved()
        t.a.approve=lambda msg,shell=False: shell
        with self.assertRaises(ValueError): upstream.recover(t)
        self.assertEqual((self.root/"db.py").read_text(),BROKEN)
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        t=Swarm(Agent(p,self.r,lambda _:True))
        upstream.finish(t)
        self.assertNotIn("upstream",t.g)
        self.assertEqual(t.g["attempt"],1)
        self.assertIn("[transaction]",(self.root/"db.py").read_text())

    def test_external_edit(self):
        t=self.saved()
        (self.root/"db.py").write_text(BROKEN+"# local edit")
        with self.assertRaisesRegex(ValueError,"External change"): upstream.recover(t)
        self.assertTrue((self.root/"db.py").read_text().endswith("# local edit"))

    def test_no_budget(self):
        t=self.saved()
        t.s["repair_limit"]=0
        with self.assertRaisesRegex(ValueError,"limit"): upstream.recover(t)
        self.assertTrue(t.g["jobs"]["service.py"]["halted"])

    def test_combined(self):
        t=self.saved()
        j=t.g["jobs"]["service.py"]
        j["draft"]="import db\ndef post(path): return db.post(path,4)\n"
        t.g["examples"]=[dict(file="service.py",function="post",args=["a.db"],expect=1)]
        self.assertEqual(coordination.gate(t),[])
        self.assertIn("draft",j)
        self.assertFalse((self.root/"service.py").exists())
        self.assertIn("[transaction]",(self.root/"db.py").read_text())

    def test_failed_trial_keeps_draft_and_disk(self):
        t=self.saved()
        j=t.g["jobs"]["service.py"]
        j["draft"]="import db\ndef post(path): return db.post(path,4)\n"
        t.g["examples"]=[dict(file="service.py",function="post",args=["a.db"],expect=2)]
        with self.assertRaisesRegex(ValueError,"trial failed"): coordination.gate(t)
        self.assertEqual((self.root/"db.py").read_text(),BROKEN)
        self.assertIn("draft",j)

    def test_new_swarm(self):
        code=test_scheduler.CODE
        with patch.dict(code,{"db.py":code["db.py"].replace("ledger","transaction")}):
            self.finance()
        self.assertIn("Rechecking SQLite",self.log.getvalue())

    def test_sql_scope(self):
        data=BROKEN+'''\nmessage="transaction"
sql="""SELECT 'from transaction' FROM transaction -- from transaction"""
'''
        fixed=upstream.quote_table(data,SQL)
        self.assertIn("'from transaction' FROM [transaction] -- from transaction",fixed)
        self.assertIn('message="transaction"',fixed)
        self.assertIsNone(upstream.quote_table(fixed,SQL))
        self.assertIsNone(upstream.quote_table(data,"other error"))

    def test_flat_only(self):
        t=self.saved()
        s="from .db import post\n"
        self.assertEqual(scheduler.flat_imports(t,"service.py",s),"from db import post\n")
        self.assertEqual(scheduler.flat_imports(t,"pkg/service.py",s),s)

    def test_missing_call(self):
        files={"db.py":BROKEN,"service.py":"import db as d\nd.set_budget(4)"}
        self.assertIn("db.set_budget",next(iter(contracts.violations(files))))
        files["service.py"]="import db\ndef f(db): db.other()"
        self.assertFalse(contracts.violations(files))
