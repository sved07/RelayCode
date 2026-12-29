import unittest
import test_recovery
from relaycode import lifecycle as lc,trials,quota
from relaycode.project import digest
from relaycode.swarm import Swarm

DB="""import os,threading,sqlite3
local=threading.local()
def connect():
    if getattr(local,'db',None) is None:
        db_path=os.getenv("APP_DB_PATH","demo.db")
        conn=sqlite3.connect(db_path)
        local.db=conn
    return local.db
"""
TEST="""import unittest,os
from data import connect
class T(unittest.TestCase):
    def test_cached(self):
        os.environ["APP_DB_PATH"]="one.db"
        a=connect()
        self.assertIs(a,connect())
        a.close()
        b=connect()
        b.execute("create table t(id)")
        os.environ["APP_DB_PATH"]="two.db"
        self.assertIsNot(b,connect())
        connect().close()
    def test_normal(self):
        self.assertEqual(2+2,4)
"""
SERVER="""import threading
def start():
    srv=make_server()
    thread=threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv
"""
HTTP="""from server import start
import threading,unittest
class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv=start()
        cls.t=threading.Thread(target=cls.srv.serve_forever,daemon=True)
        cls.t.start()
    def test_fetch(self):
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status,200)
    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.t.join()
"""

class Cases(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def team(self):
        t=Swarm(self.a)
        files={"data.py":DB,"test_data.py":TEST}
        for f,raw in files.items(): (self.root/f).write_text(raw)
        t.g=dict(state="paused",task="db",approved=True,contract="cache",examples=[],jobs={f:dict(done=digest(raw),needs=[],role="developer",goal=f) for f,raw in files.items()})
        t.s.update(written=list(files),step=2,swarm_budget=60)
        quota.Budget(t).reserve()
        t.save()
        return t
    def test_trial(self):
        t=self.team()
        t.command("stabilize")
        self.assertIn("Local trial accepted",self.log.getvalue(),self.log.getvalue())
        self.assertEqual(t.g["last_run"]["count"],2)
        self.assertFalse(t.g["last_run"]["errors"])
        self.assertEqual(quota.usage(t),1)
        self.assertEqual(t.g["state"],"paused")
        self.tx.assert_not_called()
    def test_guard(self):
        t=self.team()
        (self.root/"data.py").write_text(DB+"# changed")
        t.command("stabilize")
        self.assertIn("Project changed",self.log.getvalue())
        self.tx.assert_not_called()
    def test_decline(self):
        t=self.team()
        self.a.prompt=lambda _:False
        t.command("stabilize")
        self.assertEqual((self.root/"data.py").read_text(),DB)
        self.assertIn("declined",self.log.getvalue())
    def test_cache_active_transaction(self):
        ns={}
        raw=lc.cache(DB)
        self.assertEqual(lc.cache(raw),raw)
        exec(raw,ns)
        from unittest.mock import patch
        import os
        with patch.dict(os.environ,APP_DB_PATH=":memory:"):
            c=ns["connect"]()
            try:
                c.execute("BEGIN")
                os.environ["APP_DB_PATH"]="other.db"
                with self.assertRaises(RuntimeError):ns["connect"]()
                self.assertTrue(c.in_transaction)
            finally: c.close()
    def test_factory(self):
        new=lc.http(HTTP,lc.factories({"server.py":SERVER}))
        self.assertNotIn("serve_forever",new)
        self.assertIn("server_close()",new)
        self.assertIn("timeout=5",new)
        trials.check_assertions(HTTP,new)
        self.assertEqual(lc.http(new,{("server","start")}),new)
    def test_factory_without_start(self):
        owners=lc.factories({"server.py":SERVER.replace("thread.start()","pass")})
        self.assertIn("serve_forever",lc.http(HTTP,owners))
    def test_timeout(self):
        text=b"import time,unittest\nclass T(unittest.TestCase):\n def test_slow(self): time.sleep(6)"
        t=self.team()
        with self.assertRaisesRegex(trials.TrialTimeout,"test_slow"):
            trials.run(t,{"test_slow.py":text},"Timeout",timeout=1.5)
        self.assertIn("test_slow",t.g["timeout_detail"])
        self.assertNotIn("last_run",t.g)
    def test_clusters(self):
        trace='  File "./data.py", line 9, in connect\nValueError: closed'
        self.assertEqual(lc.causes({"errors":[("t1",trace),("t2",trace)]}),[("data.py:9 • ValueError: closed",2)])
    def test_control_requires_all_passes(self):
        base=dict(ok=["a","b"],errors=[],count=2,skipped=[],complete_control=True)
        self.assertFalse(trials.compare(base,base))
        self.assertTrue(trials.compare(base,dict(base,ok=["a"],skipped=["b"])))
        self.assertTrue(trials.compare(dict(base,complete_control=False),base))
    def test_row_projection(self):
        db="DDL='CREATE TABLE events (id INTEGER PRIMARY KEY, day TEXT, internal TEXT)'"
        models="""from dataclasses import dataclass
from datetime import date
@dataclass
class Event:
    id:int
    day:date
def to_dict(obj): return obj
"""
        source="""from models import Event,to_dict
from datetime import date
def events(cur):
    cur.execute("SELECT * FROM events")
    rows=cur.fetchall()
    return [to_dict(row) for row in rows]
"""
        result=lc.mapping_edits(source,{"db.py":db,"models.py":models})
        self.assertIn("date.fromisoformat",result)
        self.assertIn("Event(",result)
        self.assertNotIn("internal",result)
        compile(result,"<fixture>","exec")
        self.assertEqual(source,lc.mapping_edits(source,{"db.py":db}))
    def test_http_error_response(self):
        raw="""import urllib.request,urllib.error
from http.client import HTTPResponse
def get(req):
    try:
        with urllib.request.urlopen(req) as resp:
            status=resp.getcode()
            resp_body=resp.read()
    except urllib.error.HTTPError as e:
        status=e.code
        resp_body=e.read()
    ct=resp.getheader("Content-Type") if isinstance(resp,HTTPResponse) else None
    return status,resp_body,ct
"""
        import io,urllib.error
        from unittest.mock import patch
        ns={}
        exec(lc.http(raw,set()),ns)
        body=io.BytesIO(b'{}')
        err=urllib.error.HTTPError("",409,"conflict",{"Content-Type":"application/json"},body)
        with patch("urllib.request.urlopen",side_effect=err) as call:
            self.assertEqual(ns["get"]("local"),(409,b"{}","application/json"))
            call.assert_called_once_with("local",timeout=5)
        self.assertTrue(body.closed)
