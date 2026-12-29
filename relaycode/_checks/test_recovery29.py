import unittest
import test_recovery
from relaycode.swarm import Swarm
from relaycode.project import digest
from relaycode import recovery29,quota

class Recovery29(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def setup_project(self):
        t=Swarm(self.a)
        src="def double(x): return x\n"
        old="def double(x): return x*2\n"
        tests="import unittest,calc\nclass Check(unittest.TestCase):\n def test_zero(self): self.assertEqual(calc.double(0),0)\n"
        jobs={}
        for f,raw in [('calc.py',src),('test_calc.py',tests)]:
            (self.root/f).write_text(raw)
            jobs[f]=dict(done=digest(raw),goal="calculate",needs=[])
        t.g=dict(state="paused",task="Double",jobs=jobs,examples=[dict(file="calc.py",function="double",args=[3],expect=6)])
        t.s.update(step=0,written=list(jobs),undo=[dict(path="calc.py",before=old,after=digest(src))],swarm_budget=1)
        quota.Budget(t).reserve()
        t.save()
        return t
    def test_general(self):
        t=self.setup_project()
        t.command("recover")
        self.assertIn("x*2",(self.root/"calc.py").read_text(),self.log.getvalue())
        self.assertEqual(quota.usage(t),1)
        self.assertEqual(t.s["test_count"],1)
        self.tx.assert_not_called()
    def test_rollback(self):
        t=self.setup_project()
        asked=[]
        self.a.prompt=lambda q:asked.append(q) is None and "Project verification" not in q
        t.command("recover")
        self.assertTrue(any("Project verification" in q for q in asked),self.log.getvalue())
        self.assertNotIn("x*2",(self.root/"calc.py").read_text())
        self.assertNotIn("candidate",t.g)
        self.assertNotIn("draft",t.g["jobs"]["calc.py"])
        self.assertEqual(t.g["local_attempt"],1)
    def test_changed(self):
        t=self.setup_project()
        (self.root/"calc.py").write_text("# edited")
        with self.assertRaisesRegex(ValueError,"externally"):recovery29.recover(t)
    def test_missing(self):
        t=self.setup_project()
        t.g["examples"]=[]
        with self.assertRaisesRegex(ValueError,"No saved"):recovery29.recover(t)
    def test_mismatch(self):
        t=self.setup_project()
        with self.assertRaisesRegex(ValueError,"does not match"):recovery29.reviewed(t,{})
