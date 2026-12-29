import unittest
import test_recovery
from relaycode import fixtures,coordination,coord33,trials,quota,reconcile
from relaycode.swarm import Swarm
from relaycode.project import digest

DB="""import os,sqlite3
def connect():
    c=sqlite3.connect(os.environ["LIBRARY_DB_PATH"])
    c.executescript("CREATE TABLE IF NOT EXISTS books(id INTEGER PRIMARY KEY); CREATE TABLE IF NOT EXISTS borrowers(id INTEGER PRIMARY KEY,name TEXT,email TEXT);")
    return c
"""
SERVICE="""from db import connect
def add_book(data):
    with connect() as c:
        return c.execute("INSERT INTO books DEFAULT VALUES").lastrowid
def checkout_book(book_id,borrower_id,date):
    with connect() as c:
        if not c.execute("SELECT id FROM borrowers WHERE id=?",(borrower_id,)).fetchone():
            raise ValueError("Borrower not found")
        return dict(book_id=book_id,borrower_id=borrower_id,loan_id=1)
"""
def cases():
    return [dict(file="service.py",function="add_book",args=[{}],expect=1),
            dict(file="service.py",function="checkout_book",args=[1,1,"2025-01-01"],expect=dict(loan_id=1,book_id=1,borrower_id=1))]

class FixtureTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def team(self,bad=False):
        t=Swarm(self.a)
        (self.root/"db.py").write_text(DB)
        src=SERVICE+"# before\n"
        jobs={"db.py":dict(done=digest(DB),needs=[],goal="db",role="developer"),
              "service.py":dict(draft=src,base=None,needs=["db.py"],goal="books",role="developer")}
        t.g=dict(state="paused",task="library",jobs=jobs,approved=True,examples=cases(),rules={"temp_db":"LIBRARY_DB_PATH"},contract="library",incremental=True)
        if bad:t.g["examples"][1]["expect"]["loan_id"]=8
        t.s.update(step=1,written=["db.py"],swarm_budget=40)
        scope={"db.py":DB,"service.py":src}
        base=trials.capture(self.p)
        key=reconcile.snapshot_id(trials.stamp(base),scope,t.g)
        msg="ValueError: Borrower not found"
        t.g["interface_work"]=dict(id=key,scope=list(scope),steps=2,rejections={},v33=True,calls33=2,stalls33=2,blocked="service.py",changes={"service.py":SERVICE},runtime=msg)
        t.g["joint_failed"]={trials.stamp(dict(base,**{"service.py":SERVICE.encode()})):msg}
        m=quota.Budget(t)
        for _ in range(32):m.reserve()
        t.save()
        return t
    def test_resume(self):
        t=self.team()
        t.command("preflight")
        self.assertIn("Preflight passed",self.log.getvalue())
        self.assertFalse((self.root/"service.py").exists())
        t.command("resume")
        self.assertIn("Interface checks passed",self.log.getvalue(),self.log.getvalue())
        self.assertEqual((self.root/"service.py").read_text(),SERVICE)
        self.assertEqual(quota.usage(t),32)
        self.tx.assert_not_called()
    def test_wrong_result(self):
        t=self.team(True)
        t.command("resume")
        self.assertIn("Outcome disagrees",self.log.getvalue())
        self.assertFalse((self.root/"service.py").exists())
        self.tx.assert_not_called()
    def test_negative(self):
        t=self.team()
        negative=cases()[1]
        negative.pop("expect")
        negative["raises"]="ValueError"
        self.assertFalse(coordination.probe(t,{"service.py":SERVICE.encode(),"db.py":DB.encode()},["service.py"],[cases()[0],negative]))
        self.assertNotIn("Checkout fixture",self.log.getvalue())
    def test_graph(self):
        t=self.team()
        source=b"def a(): return {'id':27}\ndef b(x): return x+1\ndef c(n): return n*2"
        steps=[dict(function="b",args=["@ref/start.id"],save="next"),dict(function="a",args=[],save="start")]
        row=dict(file="service.py",function="c",args=["@ref/next"],setup=steps,expect=56)
        self.assertFalse(coordination.probe(t,{"service.py":source},["service.py"],[row]))
        steps[0]["args"]=["@ref/start.missing"]
        with self.assertRaisesRegex(ValueError,"Fixture blocked"):
            coordination.probe(t,{"service.py":source},["service.py"],[row])
    def test_reject_graph(self):
        for names in [("a","b"),("a","a"),("a","c")]:
            steps=[dict(function="create",args=["@ref/b"],save=names[0]),dict(function="create",args=["@ref/a"],save=names[1])]
            with self.assertRaises(ValueError):fixtures.ordered(dict(setup=steps,args=[]))
    def test_parser(self):
        src={"db.py":"import json\ndef a(): return 1\n"}
        text="~~~python\n# path: db.py\nimport json\ndef a(): return 2\n~~~".replace("~~~",chr(96)*3)
        self.assertIn("return 2",coord33.parse(text,src,"db.py")["db.py"])
        with self.assertRaises(ValueError):coord33.parse(text.replace("import json","import os"),src,"db.py")
    def test_fenced_wrong_target(self):
        fence=chr(96)*3
        with self.assertRaises(ValueError):
            coord33.parse("# FILE: other.py\n"+fence+"python\ndef a(): return 9\n"+fence,{"db.py":"def a(): return 1"},"db.py")
    def test_ambiguous_schema(self):
        t=self.team()
        raw=DB.replace("email TEXT","email TEXT,extra INTEGER NOT NULL")
        with self.assertRaisesRegex(ValueError,"Unknown borrower schema"):
            coordination.probe(t,{"service.py":SERVICE.encode(),"db.py":raw.encode()},["service.py"],cases())
        self.tx.assert_not_called()
    def test_stale_preflight(self):
        t=self.team()
        (self.root/"db.py").write_text(DB+"# changed\n")
        t.command("preflight")
        self.assertIn("Changed dependency",self.log.getvalue())
        self.tx.assert_not_called()
