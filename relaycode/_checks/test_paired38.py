import unittest
from unittest.mock import patch
import test_recovery
from relaycode import paired,repair,trials,httpcheck
from relaycode.project import digest
from relaycode.swarm import Swarm

FILES={"router.py":"from service import old\ndef handle_request(x):\n    return old(x)\n",
       "service.py":"def old(x):\n    return x\n",
       "test_router.py":"""import unittest
from router import handle_request
class Test(unittest.TestCase):
    def test_first(self): self.assertEqual(handle_request(1),2)
    def test_second(self): self.assertEqual(handle_request(2),3)
"""}
ANSWER="""# FILE: router.py
def handle_request(x):
    return successor(x)
# FILE: service.py
def successor(x):
    return x+1
"""

class Pair(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def proposal(self,text=ANSWER):
        return paired.parse(text,FILES,"router.py","service.py")

    def team(self):
        t=Swarm(self.a)
        jobs={}
        for name,src in FILES.items():
            (self.root/name).write_text(src)
            jobs[name]=dict(done=digest(src),needs=[],goal=name,role="developer")
        t.g=dict(task="Fix router",state="paused",approved=True,jobs=jobs)
        t.s.update(step=3,written=list(jobs))
        t.save()
        return t

    def test_model(self):
        t=self.team()
        with patch.object(repair.debuggers,"proposals",return_value=[ANSWER]) as ask:
            changes,_=repair.model_repairs(t,FILES,"test_router.Test.test_first\nAssertionError")
        ask.assert_called_once()
        self.assertEqual(changes,self.proposal())
        self.assertIn("from service import successor",changes["router.py"])

    def test_reject_test(self):
        with self.assertRaises(ValueError):self.proposal(ANSWER.replace("service.py","test_router.py"))

    def test_reject_extra(self):
        with self.assertRaises(ValueError):self.proposal(ANSWER+"print(1)\n")

    def test_reject_unused(self):
        with self.assertRaises(ValueError):self.proposal(ANSWER.replace("return successor","return other"))

    def test_reject_signature(self):
        with self.assertRaises(ValueError):self.proposal(ANSWER.replace("handle_request(x)","handle_request(x,y)"))

    def test_require_http(self):
        with self.assertRaisesRegex(ValueError,"http"):paired.command(self.team(),"pair router.py service.py")
        self.tx.assert_not_called()

    def trial(self,t):
        files=trials.capture(t.p)
        base=trials.run(t,files,"Baseline")
        t.g["baseline"]=dict(stamp=trials.stamp(files),results=base)
        return trials.trial(t,files,base,self.proposal(),"test",refine=False)

    def unchanged(self,t,retained=False):
        for name,src in FILES.items():
            self.assertEqual((self.root/name).read_text(),src)
            self.assertEqual(t.g["jobs"][name]["done"],digest(src))
        self.assertNotIn("promoting",t.g)
        self.assertEqual("candidate" in t.g,retained)

    def test_second_write_error(self):
        t=self.team()
        real=t.apply
        def apply(f,j):
            if f=="router.py":raise OSError("second write")
            real(f,j)
        with patch.object(t,"apply",side_effect=apply),self.assertRaisesRegex(OSError,"second write"):
            self.trial(t)
        self.unchanged(t,True)
        self.assertTrue(trials.promote(t))

    def test_lost_gain(self):
        t=self.team()
        real=trials.run
        def run(*args,**kw):
            result=real(*args,**kw)
            if kw.get("live"):
                result["errors"].append([result["ok"].pop(),"regression"])
            return result
        with patch.object(trials,"run",side_effect=run):
            self.assertFalse(self.trial(t))
        self.assertIn("Lost paired",t.g["last_diagnosis"])
        self.unchanged(t)

    def test_lost_http(self):
        t=self.team()
        t.g["http37"]=dict(plan={},results=["failed"],stamp=trials.stamp(trials.capture(t.p)))
        with patch.object(httpcheck,"check",side_effect=[[""],["failed"]]):
            self.assertFalse(self.trial(t))
        self.unchanged(t)

    def test_pair_passes(self):
        t=self.team()
        self.assertTrue(self.trial(t))
        self.assertEqual(len(t.g["last_run"]["ok"]),2)
        self.tx.assert_not_called()

    def test_lookup_scope(self):
        sources={"router.py":"""from store import search_items
def route(method,item_id):
    try:
        if method=="GET":
            return search_items(str(item_id))
    except KeyError:
        return 404
""","store.py":'''schema="CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)"
def search_items(query):
    conn=get_connection()
    cur=conn.cursor()
    pat=f"%{query}%"
    cur.execute("SELECT * FROM items WHERE name LIKE ?",(pat,))
    rows=cur.fetchall()
    return [dict(row) for row in rows]
'''}
        checks=dict(plan=dict(checks=[["GET","/items/1",None,200,{"id":1}],["GET","/items/99",None,404]]),
                    results=["shape","status"])
        self.assertFalse(paired.local(sources,None))
        change=paired.local(sources,checks)
        self.assertIn("get_item(item_id)",change["router.py"])
        self.assertIn("WHERE id = ?",change["store.py"])
        sources["store.py"]=sources["store.py"].replace("WHERE name","WHERE tenant = 1 AND name")
        self.assertFalse(paired.local(sources,checks))
