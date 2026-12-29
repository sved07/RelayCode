from relaycode._checks.loopback501 import LOOPBACK
import unittest
import test_recovery
from relaycode import coordination,quota,scheduler,endpoints
from relaycode.swarm import Swarm
from relaycode.project import Project
from relaycode.__main__ import Agent

def row(*args):
    return dict(file="api.py",function="handle_request",args=list(args),expect=[200,{}])

class Endpoints(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    def team(self):
        t=Swarm(self.a)
        t.g=dict(state="paused",task="REST API",jobs={"api.py":dict(goal="API",role="developer",needs=[])},examples=[])
        return t

    def test_paths(self):
        for route in ["/","/books","/books/12","/api/v1/books?title=abc&limit=2"]:
            rows=[row("GET",route),row({"method":"GET","path":route})]
            self.assertEqual(scheduler.examples(rows,{}),rows)
    def test_unsafe(self):
        for path in ['/etc/passwd','/tmp/data','/private/var','//host','/books/../x','/%2e%2e','/books%252f','/a\\b','/books?x=/tmp','file:///x','C:/foo','/books#x']:
            with self.subTest(path=path), self.assertRaises(ValueError):
                scheduler.examples([row("GET",path)],{})
    def test_nested(self):
        for r in [row("POST","/books",{"path":"/etc/passwd"}),row("/books"),row({"method":"GET","path":"/books","nested":["/tmp/f"]}),dict(row("GET","/books"),function="read")]:
            with self.assertRaises(ValueError): scheduler.examples([r],{})
        rows=scheduler.examples([row("GET","/books","/tmp/db.sqlite")],{})
        self.assertTrue(rows[0]["args"][2].startswith("@db/"))
        self.assertEqual(rows,scheduler.examples(rows,{}))
    def test_signature(self):
        t=self.team()
        for names in ["method,filename","mode,path","method,path"]:
            error=coordination.probe(t,{"api.py":f"def handle_request({names}): return 200, {{}}".encode()},["api.py"],[row("GET","/books")])
            self.assertEqual(bool(error),names!="method,path",error)
    def test_dictionary(self):
        error=coordination.probe(self.team(),{"api.py":b"def handle_request(request): return (200 if request['path']=='/loans' else 404), {}"},["api.py"],[row(dict(method="GET",path="/loans"))])
        self.assertFalse(error,error)
    def test_hold(self):
        t=self.team()
        t.g["examples"]=[row("GET","/books"),row("GET","/tmp/bad")]
        endpoints.prepare(t)
        endpoints.prepare(t)
        self.assertEqual(len(t.g["held_examples"]),1)
        self.assertEqual(len(t.g["examples"]),1)
        t.save("paused")
        with self.assertRaises(ValueError):endpoints.edit(t,'example 1 ["GET","/etc/passwd"]')
        t.command('example 1 ["GET","/loans"]')
        self.assertEqual(t.g["examples"][1],row("GET","/loans"))
        self.assertFalse(t.g["held_examples"])
        self.tx.assert_not_called()
    def test_resume_saved_plan(self):
        t=self.team()
        t.g["jobs"].update({f"m{i}.py":dict(goal="module",role="developer",needs=[]) for i in range(10)})
        t.g.update(contract="handle_request(method,path)",examples=[row("GET",f"/books/{i}") for i in range(5)])
        t.s.update(swarm_budget=40,step=0,written=[])
        quota.Budget(t).reserve()
        t.save()
        project=Project(self.root,self.home)
        self.addCleanup(project.db.close)
        t=Swarm(Agent(project,self.r,lambda _:False))
        t.command("resume")
        self.assertIn("Plan declined",self.log.getvalue())
        self.assertEqual((len(t.g["jobs"]),len(t.g["examples"]),quota.usage(t)),(11,5,1))
        self.tx.assert_not_called()
    def test_preview(self):
        t=self.team()
        t.g["examples"]=[row("GET","/books"),row("GET","/tmp/bad")]
        t.save()
        t.command("examples")
        self.assertEqual(t.g["state"],"paused")
        self.assertIn("1 active • 1 held",self.log.getvalue())
        self.tx.assert_not_called()

    def test_loopback(self):
        source=LOOPBACK.encode()+b"""
import http.client, threading
from http.server import BaseHTTPRequestHandler,HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path=='/books/2' else 404)
        self.end_headers()
def handle_request(method,path):
    with LocalHTTPServer(('127.0.0.1',0),Handler) as server:
        server.timeout=3
        thread=threading.Thread(target=server.handle_request,daemon=True)
        thread.start()
        conn=http.client.HTTPConnection(*server.server_address, timeout=3)
        try:
            conn.request(method,path)
            status=conn.getresponse().status
        finally:
            conn.close()
            thread.join(timeout=4)
            if thread.is_alive(): raise RuntimeError("Loopback worker did not exit")
        return status,{}
"""
        t=self.team()
        self.assertFalse(coordination.probe(t,{"api.py":source},["api.py"],[row("GET","/books/2")]))
        self.assertIn("Outcome disagrees",coordination.probe(t,{"api.py":source},["api.py"],[row("GET","/wrong")]))

    def test_probe_timeout_blocks_acceptance(self):
        import subprocess
        from unittest.mock import patch
        team = self.team()
        error = subprocess.TimeoutExpired("probe", 25)
        with patch.object(coordination.subprocess, "run", side_effect=error):
            with self.assertRaisesRegex(ValueError, "Integration probe timed out after 25 seconds"):
                coordination.probe(team, {"api.py": b"pass"}, ["api.py"], [])
