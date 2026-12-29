import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import test_quality,test_recovery
from relaycode import trials,reliability as checks,benchmark as b,drafts
from relaycode.swarm import Swarm

LOCK="""import threading
class Store:
    def __init__(self):self.guard=threading.Lock()
    def write(self):
        with self.guard:self.save()
    def save(self):self.flush()
    def flush(self):
        with self.guard:pass
"""
SQL="""class Store:
    schema='create table if not exists items(id integer primary key, state text)'
    def move(self):
        self.db.execute('update items set state=? where id=?')
"""
class Reliability(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    team=test_quality.Quality.team

    def test_nested(self):
        self.assertIn("write -> save -> flush",checks.regression("",LOCK))

    def test_reentrant_and_separate(self):
        self.assertFalse(checks.lock_cycles(LOCK.replace("Lock()","RLock()")))
        self.assertFalse(checks.lock_cycles(LOCK.replace("with self.guard:pass","with self.other:pass")))
        self.assertFalse(checks.regression(LOCK,LOCK))

    def test_identity(self):
        new=SQL.replace("update items set state=? where id=?","delete from items where id=?; insert into items(state) values (?)")
        self.assertIn("Identity",checks.regression(SQL,new))
        self.assertFalse(checks.regression(SQL,new.replace("items(state)","items(id,state)")))

    def test_document(self):
        with self.assertRaises(ValueError):checks.documentation("# License\nMIT","make tool")
        checks.documentation("# License\nMIT","include MIT license")
        with self.assertRaises(ValueError):checks.documentation("Ran 10 tests in 0.3s","make tool")

    def test_public(self):
        src="db.execute('SELECT status FROM items')"
        with self.assertRaises(ValueError):checks.test_contract(src,"test public behavior")
        checks.test_contract(src,"verify database schema")

    def test_consolidate(self):
        t=Swarm(self.a)
        t.s.update(case45="unused",benchmark40="key")
        t.g=dict(task="request",jobs={f:dict(goal=f,needs=[]) for f in ["foo.py","test_a.py","test_b.py","README.md"]})
        drafts.compact(t)
        self.assertEqual(len(t.g["jobs"]),3)
        self.assertIn("test_b.py",t.g["jobs"]["test_a.py"]["goal"])
        self.assertEqual(t.g["jobs"]["test_a.py"]["needs"],["foo.py"])

    def test_missing_classification(self):
        with patch("relaycode.benchmark.request",side_effect=[HTTPError("url",429,"limit",{},None),{},OSError(),"reply"]):
            m=b.Meter(self.home,"x")
            with self.assertRaises(HTTPError):m("p",{})
            m("p",{})
            with self.assertRaises(OSError):m("p",{})
            self.assertEqual(m.totals(),(3,0,0))
            self.assertEqual(m.missing(),{"HTTP 429":1,"response without usage":1,"transport failure":1})

    def test_timeout(self):
        t=self.team({"m.py":"x=1\n"})
        files=trials.capture(self.p)
        with patch.object(trials,"run",side_effect=trials.TrialTimeout("deadline")) as run:
            for _ in range(2):
                self.assertFalse(trials.trial(t,files,{"count":1},{"m.py":"x=2\n"},"try",charge=True))
            run.assert_called_once()
        self.assertEqual(t.g["attempt"],1)
        self.assertIn("deadline",t.g["last_diagnosis"])
        self.assertEqual(files,trials.capture(self.p))

    def test_live_timeout(self):
        t=self.team({"m.py":"x=1\n"})
        files=trials.capture(self.p)
        before=dict(ok=[],count=1,errors=[["case","failed"]],skipped=[])
        t.g["baseline"]=dict(results=before)
        after=dict(ok=["case"],count=1,errors=[],skipped=[])
        with patch.object(trials,"run",side_effect=[after,trials.TrialTimeout("deadline")]):
            self.assertFalse(trials.trial(t,files,before,{"m.py":"x=2\n"},"try",charge=True))
        self.assertNotIn("candidate",t.g)
        self.assertNotIn("draft",t.g["jobs"]["m.py"])
        self.assertEqual(files,trials.capture(self.p))

    def test_regex(self):
        from relaycode import benchcases45
        for src,banned in [('import re\nx=re.compile("ab")',False),('compile("a","b","exec")',True),
                ('from builtins import eval as e\ne("1")',True)]:
            path=self.root/"code.py"
            path.write_text(src)
            with patch("pathlib.Path.cwd",return_value=self.root):
                case=benchcases45.Expr("test_static_rules")
                if banned:
                    with self.assertRaises(AssertionError):case.test_static_rules()
                else:case.test_static_rules()

    def test_unknown_cleanup(self):
        raw="from store import Store\nclass T:\n def setUp(self):self.s=Store()\n def tearDown(self):self.s.close()"
        api="class Store\nStore.__init__(self)"
        with self.assertRaises(ValueError):checks.public_calls(raw,"persist records",{"store.py":api})
        checks.public_calls(raw,"persist records",{"store.py":api+"\nStore.close(self)"})

    def test_unknown_error_body(self):
        raw='class T:\n def test_missing(self):self.assertIn("Not Found",body)'
        with self.assertRaises(ValueError):checks.public_calls(raw,"HTTP return 404",{})
        checks.public_calls(raw,"HTTP response body contains Not Found",{})

    def test_focused_timeout(self):
        t=self.team({"m.py":"x=1\n"})
        t.targets=["case"]
        files=trials.capture(self.p)
        with patch.object(trials,"run",side_effect=trials.TrialTimeout("focused deadline")):
            self.assertFalse(trials.trial(t,files,{"count":10},{"m.py":"x=2\n"},"try",charge=True))
        self.assertIn("focused deadline",t.g["last_diagnosis"])
        self.assertEqual(files,trials.capture(self.p))
