from relaycode._checks.loopback501 import LOOPBACK
import json
import shutil
import subprocess
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
import test_recovery
import test_repair
from relaycode.project import digest
from relaycode.swarm import Swarm
from relaycode.quality import check_test,fixture_change,decode_object
from relaycode.verification import observe
from relaycode.router import BIG

SERVER=LOOPBACK+"""import unittest
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from http.client import HTTPConnection
from threading import Thread

class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=LocalThreadingHTTPServer(("127.0.0.1",0),BaseHTTPRequestHandler)
        cls.addClassCleanup(cls.server.server_close)
        cls.port = 0
        if cls.port==0:
            raise RuntimeError("Server did not start in time")
        t=Thread(target=cls.server.serve_forever,args=(0.01,))
        t.start()
        cls.addClassCleanup(t.join)
        cls.addClassCleanup(cls.server.shutdown)

    def test_http(self):
        conn=HTTPConnection("127.0.0.1",self.port,timeout=2)
        self.addCleanup(conn.close)
        conn.request("GET","/")
        self.assertEqual(conn.getresponse().status,501)
"""

def job(f,**kw):
    return dict(role="tester" if f.startswith("test_") else "developer",needs=[],goal=f,**kw)

class Quality(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp
    prepare=test_repair.RecoveryTests.prepare

    def team(self,files,task="Implement",pending=()):
        jobs={}
        for f,raw in files.items():
            (self.root/f).write_text(raw)
            jobs[f]=job(f,done=digest(raw))
        jobs.update({f:job(f) for f in pending})
        self.p.state.update(task=task,step=0,written=list(files),
            swarm=dict(task=task,approved=True,contract="API",jobs=jobs))
        self.a.learning=False
        team=Swarm(self.a)
        team.save()
        return team

    def test_wrong_role(self):
        with self.assertRaises(ValueError):
            check_test("test_models.py","class Task: pass")

    def test_contamination(self):
        with self.assertRaises(ValueError):
            check_test("test_models.py",test_repair.TEST,["models.py"])

    def test_copy(self):
        from relaycode.quality import reject_copies
        with self.assertRaises(ValueError):
            reject_copies("def add(x,y): return x+y\n"+test_repair.TEST,["def add(x,y): return x + y"])

    def test_valid(self):
        check_test("test_calc.py",test_repair.TEST,["calc.py"])

    def test_legacy_reopen(self):
        team=self.team({"test_calc.py":"def add(a,b): return a+b","calc.py":"def add(a,b): return a+b"})
        self.tx.return_value=test_recovery.plain(test_repair.TEST)
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.tx.assert_called_once()
        self.assertEqual((self.root/"calc.py").read_text(),"def add(a,b): return a+b")

    def test_feedback(self):
        team=self.team({},pending=["x.py"])
        self.tx.side_effect=[test_recovery.plain("def broken("),test_recovery.plain("x=3")]
        team.command("resume")
        data=json.loads(self.tx.call_args.args[1]["messages"][-1]["content"])
        self.assertIn("line 1",data["feedback"])
        self.assertEqual(team.g["state"],"complete")

    def test_outage_not_rejection(self):
        team=self.team({},pending=["x.py"])
        self.r.routes=[("groq",BIG),("openrouter","fallback")]
        self.tx.side_effect=[HTTPError("",429,"",{"Retry-After":"30"},None),
            test_recovery.plain("x=("),test_recovery.plain("x=3")]
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(team.g["jobs"]["x.py"]["rejected"],1)
        self.assertEqual(team.g["jobs"]["x.py"]["unavailable"],1)

    def test_json_retry(self):
        team=self.prepare()
        self.r.ask.side_effect=['{"reason":',self.r.ask.return_value]
        team.command("resume")
        self.assertEqual(team.g["state"],"complete")
        self.assertEqual(team.g["attempt"],1)
        self.assertEqual(team.g["format_errors"],1)

    def test_invalid_json_stop(self):
        team=self.prepare()
        self.r.ask.return_value='{"reason":'
        team.command("resume")
        self.assertEqual(team.g["state"],"paused")
        self.assertEqual(team.g.get("attempt",0),0)
        self.assertIn("a-b",(self.root/"calc.py").read_text())

    def test_ambiguous(self):
        with self.assertRaises(ValueError):
            decode_object('{"a":1} {"a":2}')

    def test_port_repair(self):
        team=self.team({"server.py":"# example","test_server.py":SERVER})
        self.r.ask=Mock(return_value=json.dumps(dict(reason="use assigned port",edits=[
            dict(path="test_server.py",old="cls.port = 0",new="cls.port = cls.server.server_address[1]")])))
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(team.g["attempt"],1)
        self.assertEqual(self.p.state["test_count"],1)

    def test_refuse_test_changes(self):
        self.assertFalse(fixture_change(SERVER,SERVER.replace("501","200"),"server setUpClass"))

    def test_skips(self):
        observe(self.p,dict(action="run",argv=["python3","-m","unittest"]),"Exit 0 • test\nRan 20 tests in 1s\nOK (skipped=3)")
        self.assertEqual(self.p.state["test_count"],17)

    def test_supplement(self):
        team=self.team({"calc.py":"def add(a,b): return a+b","test_calc.py":test_repair.TEST},"Run 2 unit and integration tests")
        self.tx.return_value=test_recovery.plain(test_repair.TEST.replace("test_sum","test_zero").replace("2, 3), 5","0, 0), 0"))
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(self.p.state["test_count"],2)

    @unittest.skipUnless(shutil.which("git"),"Git optional")
    def test_private_git(self):
        team=self.team({"app.py":"x=123"})
        (self.root/"other.py").write_text("private")
        team.command("checkpoint")
        self.assertIn("checkpoint",team.g,self.log.getvalue())
        repo=next((self.home/"backups").glob("*.git"))
        self.assertEqual(subprocess.check_output(["git","--git-dir",str(repo),"ls-tree","--name-only",team.g["checkpoint"]]),b"app.py\n")
        self.assertFalse((self.root/".git").exists())
