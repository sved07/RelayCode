from relaycode._checks.loopback501 import LOOPBACK
import unittest
from unittest.mock import patch
import test_recovery
from relaycode import direct,httpcheck as h,trials,quota
from relaycode.swarm import Swarm
from relaycode.project import digest

SERVER=LOOPBACK+"""import threading,json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(b'{"error":"missing"}')
def run_server(host,port):
    server=LocalThreadingHTTPServer((host,port),H)
    threading.Thread(target=server.serve_forever,kwargs={"poll_interval":0.02},daemon=True).start()
    return server
"""
PLAN={"env":"TEMP_DB_PATH","checks":[["GET","/x",None,404,{"error":"missing"}]]}

class HTTP(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def test_contract(self):
        for row in [["GET","https://example.com",None,404],["GET","//external",None,404],["GET","/a",None,True]]:
            with self.assertRaises(ValueError): h.validate(dict(PLAN,checks=[row]))
        self.assertEqual(len(h.validate(h.library())["checks"]),18)
    def test_semantics(self):
        src="def f(): raise ValueError('Borrower not found')"
        self.assertTrue(h.exception_risk(src,src.replace("ValueError","sqlite3.IntegrityError")))
        self.assertFalse(h.exception_risk(src,src.replace("ValueError","KeyError")))
    def test_trace_priority(self):
        files={"db.py":"def f(): pass","router.py":"def handle_request(req): pass","server.py":"class H(BaseHTTPRequestHandler): pass"}
        self.assertEqual(direct.target(files,"test_integration_http.A.test_create",files),"router.py")
        self.assertEqual(direct.target(files,'test_integration_http.A.test_create\nFile "./db.py", line 17',files),"db.py")
    def test_real_status(self):
        team=Swarm(self.a)
        files={"server.py":SERVER.encode()}
        self.assertEqual(h.check(team,files,PLAN,"baseline"),[""])
        team.g["http37"]=dict(plan=PLAN,stamp=trials.stamp(files),results=[""])
        self.assertIn("Lost HTTP",h.regression(team,files,{"server.py":SERVER.replace("404","409").encode()}))
        self.tx.assert_not_called()
    def test_stale(self):
        team=Swarm(self.a)
        team.g["http37"]=dict(plan=PLAN,stamp="old",results=[""])
        with self.assertRaisesRegex(ValueError,"baseline changed"):h.regression(team,{}, {})
    def test_refusal(self):
        team=Swarm(self.a)
        self.a.prompt=lambda q:False
        with self.assertRaisesRegex(ValueError,"declined"):h.check(team,{"server.py":SERVER.encode()},PLAN,"candidate")
    def test_real_trial_rejection(self):
        team=Swarm(self.a)
        sources={"server.py":SERVER,"test_server.py":"import unittest\nclass Check(unittest.TestCase):\n def test_something(self): self.assertEqual(1,1)\n"}
        for f,s in sources.items():(self.root/f).write_text(s)
        team.g=dict(task="HTTP",state="paused",jobs={f:dict(done=digest(s)) for f,s in sources.items()})
        team.save()
        files=trials.capture(team.p)
        team.g["http37"]=dict(plan=PLAN,stamp=trials.stamp(files),results=[""])
        base=dict(count=1,ok=[],skipped=[],errors=[["test_server.Check.test_something","failed"]])
        self.assertFalse(trials.trial(team,files,base,{"server.py":SERVER.replace("404","409")},"test"))
        self.assertIn("Lost HTTP",self.log.getvalue())
        self.assertEqual((self.root/"server.py").read_text(),SERVER)

    def test_numeric_bind_without_dns(self):
        namespace = {}
        exec(LOOPBACK, namespace)
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected reverse lookup")):
            for name in ("LocalHTTPServer", "LocalThreadingHTTPServer"):
                with self.subTest(server=name):
                    with namespace[name](("127.0.0.1", 0), object) as srv:
                        self.assertEqual(srv.server_name, "127.0.0.1")
                        self.assertGreater(srv.server_port, 0)
                        self.assertEqual(srv.server_port, srv.socket.getsockname()[1])

    def test_timeout_reports_last_http_stage(self):
        import subprocess
        for stage in ("import", "startup", "request", "shutdown"):
            stderr = b"" if stage == "import" else ("__HTTP_STAGE__"+stage+"\n").encode()
            timeout = subprocess.TimeoutExpired("probe", 25, stderr=stderr)
            with patch.object(h.subprocess, "run", side_effect=timeout):
                with self.assertRaisesRegex(ValueError, "25 seconds during "+stage):
                    h.check(Swarm(self.a), {"server.py":SERVER.encode()}, PLAN, "baseline")
