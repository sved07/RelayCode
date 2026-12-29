import unittest
import test_recovery
from test_swarm import reply
from relaycode import coord33 as co, quota
from relaycode.swarm import Swarm
from relaycode.project import digest

DB='DDL="CREATE TABLE items(name TEXT, quantity INTEGER NOT NULL)"\n'
SRC='def add(cur,name):\n    cur.execute("INSERT INTO items(name) VALUES (?)", (name,))\n'

class Coordination(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def team(self):
        t=Swarm(self.a)
        (self.root/"db.py").write_text(DB)
        jobs={"db.py":dict(done=digest(DB),goal="database",needs=[],role="developer"),
              "service.py":dict(draft=SRC,base=None,goal="add item",needs=["db.py"],role="developer")}
        t.g=dict(state="paused",task="Inventory",jobs=jobs,approved=True,contract="inventory",examples=[],rules={},incremental=True)
        t.s.update(step=1,written=["db.py"],swarm_budget=40)
        meter=quota.Budget(t)
        for _ in range(30): meter.reserve()
        t.save()
        return t
    def test_local(self):
        t=self.team()
        t.command("schema")
        t.command("default items.quantity 1")
        t.command("resume")
        self.assertTrue((self.root/"service.py").exists(),self.log.getvalue())
        self.assertIn("VALUES (?, 1)",(self.root/"service.py").read_text())
        self.assertEqual(quota.usage(t),30)
        self.tx.assert_not_called()
    def test_bad_replies(self):
        t=self.team()
        self.tx.return_value=reply("garbage")
        t.command("resume")
        t.command("resume")
        self.assertEqual(quota.usage(t),32,self.log.getvalue())
        self.assertFalse((self.root/"service.py").exists())
        self.assertIn("quantity",str(self.tx.call_args))
    def test_cap(self):
        t=self.team()
        t.r.budget=quota.Budget(t)
        cache={}
        for i in range(3): co.Limit(t,cache,"service.py").reserve()
        with self.assertRaises(quota.Exhausted): co.Limit(t,cache,"service.py").reserve()
        self.assertEqual(quota.usage(t),33)
    def test_restricted_sql(self):
        for text in [SRC.replace('execute("','execute(f"'),SRC.replace("VALUES (?)","VALUES (?), (?)"),SRC.replace("execute","executemany")]:
            self.assertEqual(co.insert_value(text,"items","quantity",1),text)
        once=co.insert_value(SRC,"items","quantity",2)
        self.assertEqual(once,co.insert_value(once,"items","quantity",3))
    def test_contract(self):
        job={"tables":co.schema({"db.py":DB}),"signatures":["add(cur,name)"]}
        co.validate({"db.py":job},[])
        with self.assertRaises(ValueError): co.validate({"db.py":job,"extra.py":job},[])
        with self.assertRaises(ValueError): co.validate({"db.py":job},[dict(file="db.py",function="add",args=[])])
        self.assertTrue(co.issues({"db.py":DB},{"db.py":job}))
    def test_multi(self):
        source={"a.py":"def x():\n    return 1\ndef y():\n    return 0\n","b.py":"def z():\n    return 2\n"}
        patch="def x():\n    return 3"
        self.assertIn("def y",co.parse(patch,source,"a.py")["a.py"])
        self.assertEqual(len(co.parse("# FILE: a.py\n"+patch+"\n# FILE: b.py\ndef z():\n    return 4",source,"a.py")),2)
        for bad in ["# FILE: test_a.py\n"+patch,"import os","def unknown(): pass"]:
            with self.assertRaises(ValueError): co.parse(bad,source,"a.py")
    def test_quota_after_restart(self):
        from urllib.error import HTTPError
        from io import BytesIO
        from relaycode.project import Project
        from relaycode.__main__ import Agent
        t=self.team()
        self.r.routes=[("groq",str(i)) for i in range(4)]
        def limit(*args):
            raise HTTPError("",429,"busy",{"Retry-After":"60"},BytesIO(b'{"error":{"code":"model_rate_limit_exceeded"}}'))
        self.tx.side_effect=limit
        t.command("resume")
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        other=Swarm(Agent(p,self.r,lambda _:True))
        other.command("resume")
        self.assertEqual(self.tx.call_count,3,self.log.getvalue())
        self.assertEqual(quota.usage(other),33)
        other.command("default items.quantity 2")
        other.command("resume")
        self.assertTrue((self.root/"service.py").exists(),self.log.getvalue())
        self.assertEqual(quota.usage(other),33)
    def test_no_saved_swarm(self):
        Swarm(self.a).command("schema")
        self.assertIn("No saved swarm",self.log.getvalue())
