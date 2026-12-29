import json
import unittest
from unittest.mock import patch
from relaycode import planner,quota
from relaycode.swarm import Swarm
import test_recovery
from test_swarm import reply,job
from relaycode.project import Project
from relaycode.__main__ import Agent

TASK="Python inventory CLI SQLite SKU CSV stock movements at least 25 tests"
BAD='{"jobs":[{"path":"models.py","goal":"Product"}, {"path":'
GOOD="CONTRACT|constant x\nFILE|models.py|developer||Define x\nEND"

class Planner(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def team(self):
        self.p.state["pending"]=""
        return Swarm(self.a)

    def test_rules(self):
        t=self.team()
        t.g["task"]="build"
        data=dict(contract={"api":"x"},jobs=[job("models.py")],
                  rules={"negative":False,"headers":["sku","name"],"nested":{"a":1}})
        graph,rules,_=t.validate_plan(planner.parse(json.dumps(data)))
        self.assertEqual(rules,dict(negative="false",headers='["sku","name"]',nested='{"a":1}'))
        data["rules"]=[dict(name="a",value=3),"named"]
        self.assertEqual(planner.parse(json.dumps(data))["rules"],dict(a="3",decision_2="named"))

    def test_retry_then_worker(self):
        t=self.team()
        self.tx.side_effect=[reply(BAD),reply(GOOD),reply("x=1\n")]
        t.command("build module")
        self.assertEqual(t.g["state"],"complete",self.log.getvalue())
        self.assertEqual(t.g["plan_used"],2)
        self.assertEqual(quota.usage(t),3)
        self.assertEqual(json.loads(self.tx.call_args_list[1].args[1]["messages"][-1]["content"])["hints"],[["models.py","Product"]])

    def test_line_guards(self):
        t=self.team()
        t.g["task"]="build"
        for raw in (GOOD[:-3],GOOD.replace("models.py","../escape.py"),GOOD.replace("||","|ghost.py|"),GOOD+"\nEND"):
            with self.assertRaises(ValueError):
                t.validate_plan(planner.parse(raw))

    def test_cap_and_resume(self):
        t=self.team()
        t.command("planning 1")
        self.tx.side_effect=[reply(BAD),reply(GOOD),reply("x=1\n")]
        t.command("build module")
        self.assertEqual(quota.usage(t),1)
        self.assertEqual(t.g["jobs"],{})
        t.command("failures")
        self.assertIn("Planning limit reached",self.log.getvalue())
        p=Project(self.root,self.home)
        self.addCleanup(p.db.close)
        team=Swarm(Agent(p,self.r,lambda _:True))
        team.command("planning 2")
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(quota.usage(team),3)

    def test_inventory_fallback(self):
        t=self.team()
        t.command("budget 2")
        self.tx.side_effect=[reply(BAD),reply('{"bad":,}')]
        t.command(TASK)
        self.assertEqual(t.g.get("plan_source"),"local inventory",self.log.getvalue())
        self.assertEqual(len(t.g["jobs"]),8)
        self.assertEqual(quota.usage(t),2)
        self.assertEqual(self.tx.call_count,2)

    def test_old_meter(self):
        t=self.team()
        t.g=dict(state="paused",task=TASK,jobs={})
        t.command("budget 40")
        meter=quota.Budget(t)
        for _ in range(5): meter.reserve()
        t.save()
        t.command("blueprint")
        with patch.object(t,"prepare",side_effect=ValueError("stop at worker")):
            t.command("resume")
        self.assertEqual(len(t.g["jobs"]),8,self.log.getvalue())
        self.assertEqual(quota.usage(t),5)
        self.tx.assert_not_called()

    def test_existing_file_blocks_blueprint(self):
        t=self.team()
        t.g=dict(state="paused",task=TASK,jobs={})
        t.command("blueprint")
        (self.root/"db.py").write_text("existing")
        t.command("resume")
        self.assertFalse(t.g.get("blueprint"))
        self.assertFalse(t.g["jobs"])
        self.tx.assert_not_called()

    def test_alias_parent_preserves_blueprint(self):
        import tempfile
        from pathlib import Path
        t=self.team()
        t.g=dict(state="paused",task=TASK,jobs={})
        with tempfile.TemporaryDirectory() as d:
            alias=Path(d)/"alias"
            alias.symlink_to(self.root.resolve(),target_is_directory=True)
            with patch.object(t.p,"home",alias/".local"):
                t.command("blueprint")
                self.assertTrue(t.g.get("blueprint"))
                t.command("budget 1")
                with patch.object(t,"prepare",side_effect=ValueError("stop before generation")):
                    t.command("resume")
                self.assertEqual(len(t.g["jobs"]),8)
                self.assertEqual(quota.usage(t),0)
                self.tx.assert_not_called()

    def test_alias_still_blocks_extra_files(self):
        import tempfile
        from pathlib import Path
        t=self.team()
        t.g=dict(state="paused",task=TASK,jobs={})
        with tempfile.TemporaryDirectory() as d:
            alias=Path(d)/"alias"
            alias.symlink_to(self.root.resolve(),target_is_directory=True)
            with patch.object(t.p,"home",alias/".local"):
                t.command("blueprint")
                self.assertTrue(t.g.get("blueprint"))
                (self.root/"other").symlink_to(t.p.home,target_is_directory=True)
                t.command("resume")
                self.assertFalse(t.g["jobs"])
                self.tx.assert_not_called()
