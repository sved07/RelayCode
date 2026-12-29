import json
import threading
import unittest
from unittest.mock import Mock,patch
from test_recovery import Recovery as Base
from relaycode.swarm import Swarm,validate
from relaycode.project import Project
from relaycode.__main__ import Agent


def job(path,*deps):
    return dict(path=path,role="developer",goal="write code",needs=list(deps))


def reply(text):
    return {"choices":[{"message":{"content":text}}],"usage":{"total_tokens":20}}


class Team(unittest.TestCase):
    setUp=Base.setUp

    def start(self, jobs):
        self.p.state["pending"]=""
        self.r.routes=[("groq","one"),("openrouter","two")]
        self.plan=json.dumps(dict(contract="API",jobs=jobs))
        return Swarm(self.a)

    def test_parallel_and_dependency(self):
        barrier=threading.Barrier(2,timeout=3)
        team=self.start([job("a.py"),job("b.py"),job("c.py","a.py","b.py")])
        def call(provider,body):
            data=json.loads(body["messages"][-1]["content"])
            if not data.get("path"):
                return reply(self.plan)
            if data["path"]!="c.py":
                barrier.wait()
            else:
                self.assertEqual(set(data["dependencies"]),{"a.py","b.py"})
                self.assertTrue((self.root/"a.py").exists())
            return reply("x=1\n")
        self.tx.side_effect=call
        team.command("Implement")
        self.assertEqual(team.g["state"],"complete")
        self.assertEqual(self.r.tokens,80)
        self.assertEqual(self.r.requests,4)

    def test_unsafe_graph(self):
        for jobs in [[job("A.py"),job("a.py")],[job("../bad")],[job("a","b"),job("b","a")],
                     [job("a","bad")],[job("a"),job("a/b")],[job(".env")]]:
            with self.assertRaises(ValueError):
                validate(self.p,dict(contract="API",jobs=jobs))

    def test_restart_staged(self):
        team=self.start([job("cool.py")])
        self.a.prompt=Mock(side_effect=[True,True,False])
        self.tx.side_effect=[reply(self.plan),reply("x=3")]
        team.command("Build")
        self.assertEqual(team.g["state"],"paused")
        self.assertFalse((self.root/"cool.py").exists())
        restored=Project(self.root,self.home)
        self.addCleanup(restored.db.close)
        resumed=Swarm(Agent(restored,self.r,lambda _:True))
        resumed.command("resume")
        self.assertEqual(resumed.g["state"],"complete")
        self.assertEqual(self.tx.call_count,2)
        self.assertEqual((self.root/"cool.py").read_text(),"x=3")

    def test_stale_proposal(self):
        team=self.start([job("app.py")])
        def change(provider,body):
            if self.tx.call_count==1:
                return reply(self.plan)
            (self.root/"app.py").write_text("user=1")
            return reply("agent=1")
        self.tx.side_effect=change
        team.command("Build")
        self.assertEqual(team.g["state"],"paused")
        self.assertEqual((self.root/"app.py").read_text(),"user=1")
        team.command("cancel")
        self.assertFalse(self.p.state["pending"])

    def test_fallback(self):
        from urllib.error import HTTPError
        team=self.start([job("x.py")])
        self.tx.side_effect=[reply(self.plan),HTTPError("",429,"",{"Retry-After":"30"},None),reply("x=1")]
        team.command("Build")
        self.assertEqual(team.g["state"],"complete")
        self.assertEqual(self.tx.call_args.args[0],"openrouter")
        self.assertTrue(self.r.wait("groq","one"))

    def test_undo(self):
        team=self.start([job("x.py")])
        self.tx.side_effect=[reply(self.plan),reply("x=3")]
        team.command("Build")
        self.p.undo(lambda _:True)
        self.assertFalse((self.root/"x.py").exists())

    def test_answers_are_not_tasks(self):
        with patch("builtins.input",side_effect=["N","yes","/exit"]):
            self.a.loop()
        self.tx.assert_not_called()

    def test_bad_worker(self):
        team=self.start([job("x.py")])
        self.tx.side_effect=[reply(self.plan),reply("def bad("),reply("bad(")]
        team.command("Build")
        self.assertEqual(team.g["state"],"paused")
        self.assertFalse((self.root/"x.py").exists())

del Base
