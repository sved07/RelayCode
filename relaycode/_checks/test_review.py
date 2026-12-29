import json
import unittest
import test_recovery
from relaycode.review import requirements,parse,audit
from relaycode.swarm import Swarm
from relaycode.project import digest
from relaycode.verification import snapshot,outstanding

class ReviewTests(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def prepare(self):
        raw='from tempfile import NamedTemporaryFile\np=NamedTemporaryFile().name'
        (self.root/"app.py").write_text(raw)
        task="Write tests."
        self.p.state.update(task=task,written=["app.py"],test_count=1,
            swarm=dict(task=task,jobs={"app.py":dict(done=digest(raw))},auto_review=True))
        self.p.state["tested"]=snapshot(self.p)
        return Swarm(self.a)

    def test_budget_and_warning(self):
        team=self.prepare()
        team.command("review local")
        audit(team)
        self.assertEqual(team.g["audit"]["issues"],1)
        self.tx.assert_not_called()

    def test_bad_review(self):
        team=self.prepare()
        self.tx.return_value=test_recovery.plain('{"checks":[]}')
        audit(team)
        self.assertIn("unavailable",team.g["audit"]["state"])

    def test_duplicate(self):
        row=dict(id=1,status="supported",file="a",evidence="found")
        with self.assertRaises(ValueError):
            parse(json.dumps(dict(checks=[row,row])),["a","b"],{"a":"code"})

    def test_unrecognized_file(self):
        row=dict(id=1,status="supported",file="other",evidence="found")
        with self.assertRaises(ValueError):
            parse(json.dumps(dict(checks=[row])),["a"],{"a":"code"})

    def test_saved(self):
        team=self.prepare()
        row=dict(id=1,status="uncertain",file="app.py",evidence="coverage unclear")
        self.tx.return_value=test_recovery.plain(json.dumps(dict(checks=[row])))
        audit(team)
        audit(team)
        self.tx.assert_called_once()
        self.assertEqual(team.g["audit"]["issues"],2)

    def test_integration_count(self):
        self.prepare()
        self.p.state["task"]="Run 20 unit and integration tests."
        self.assertIn("count",outstanding(self.p,""))

    def test_compact(self):
        self.p.permissions="remember"
        self.p.tool(dict(action="create_file",path="long.py",content="pass\n"*90),lambda _:True)
        self.assertIn("lines hidden",self.log.getvalue())
        self.assertEqual(self.p.last_diff.count("+pass"),90)

    def test_full(self):
        self.p.tool(dict(action="create_file",path="long.py",content="pass\n"*90),lambda _:True)
        self.assertNotIn("lines hidden",self.log.getvalue())

    def test_requirements(self):
        self.assertEqual(requirements("Add a CLI. Write tests."),["Add a CLI.","Write tests."])
