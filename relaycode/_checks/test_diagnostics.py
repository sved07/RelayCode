import unittest
from relaycode import diagnostics as d
from relaycode import trials
from relaycode.project import digest
import test_recovery
from relaycode.swarm import Swarm
from unittest.mock import Mock

CLI="""import argparse
def build_parser():
    parser=argparse.ArgumentParser()
    subs=parser.add_subparsers()
    create=subs.add_parser("create")
    create.add_argument("value", type=int)
    create.set_defaults(func=execute)
    return parser
def execute(args): print(args.value)
def main():
    parser=build_parser()
    args=parser.parse_args()
    args.func(args)
if __name__=="__main__": main()
"""
TEST="""import subprocess,sys,unittest
class Cases(unittest.TestCase):
    def test_create(self):
        p=subprocess.run([sys.executable,'cli.py','create','--value','3'],capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)
"""
# literal wrapper calls are supported; actual subprocess interpreter lists are
# intentionally not interpreted as command lists to avoid matching arbitrary values.
WRAPPED="""def test_create():
    run_cli(["create","--value","3"])
"""

class Diagnostics(unittest.TestCase):
    def test_argparse(self):
        files={"cli.py":CLI,"test_cli.py":WRAPPED}
        fixes=d.proposals(files,"test_cli.py: unrecognized arguments: --value")
        self.assertEqual(len(fixes),1)
        self.assertIn("required=True",fixes[0][0]["cli.py"])
        self.assertIn("'--value'",fixes[0][0]["cli.py"])
    def test_no_trace(self):
        self.assertFalse(d.proposals({"cli.py":CLI,"test_cli.py":WRAPPED},""))
    def test_keep_explicit_positional(self):
        files={"cli.py":CLI,"test_cli.py":WRAPPED+'\ndef test_pos(): run_cli(["create","3"])'}
        self.assertFalse(d.proposals(files,"test_cli.py: unrecognized arguments: --value"))
    def test_database(self):
        raw=CLI.replace("def execute(args): print(args.value)","def _db_path(): return 'a.db'\ndef execute(args): print(_db_path())\ndef read(): return _db_path()")
        files={"cli.py":raw,"db.py":'def init_db(path):\n    conn.execute("CREATE TABLE IF NOT EXISTS data (x)")\n'}
        fix=d.proposals(files,'cli.py\nsqlite3.OperationalError: no such table: data')[0][0]
        self.assertIn("_relay_init_db(_db_path())",fix["cli.py"])
        self.assertIn("from db import init_db as _relay_init_db",fix["cli.py"])
    def test_dangerous_initializer_ignored(self):
        files={"cli.py":CLI,"db.py":'def init_db(path):\n    conn.execute("DROP TABLE data; CREATE TABLE IF NOT EXISTS data (x)")\n'}
        self.assertFalse(d.proposals(files,'cli.py\nsqlite3.OperationalError: no such table: data'))
    def test_dataclass(self):
        files={"models.py":"from dataclasses import dataclass\n@dataclass\nclass Row:\n    x:int\ndef result()->Row: return Row(1)\n",
               "entry.py":"import json\nfrom models import result\ndef main():\n    row=result()\n    print(json.dumps(row))\n"}
        fix=d.proposals(files,"entry.py: TypeError: Object of type Row is not JSON serializable")[0][0]
        self.assertIn("json.dumps(_relay_asdict(row))",fix["entry.py"])
    def test_invalid_calendar(self):
        files={"validation.py":'import re\ndef validate_date(x):\n    """Check ISO YYYY-MM-DD."""\n    if not re.match(r"^\\d{4}-\\d{2}-\\d{2}$",x):\n        raise ValueError("Bad date")\n',
               "test_cli.py":'def test_invalid_date(): run_cli(["create","--date","2025-02-30"])'}
        out=d.proposals(files,"test_cli.py test_invalid_date")[0][0]["validation.py"]
        self.assertIn("_relay_date.fromisoformat(x)",out)
        scope={}
        exec(out,scope)
        scope["validate_date"]("2024-02-29")
        with self.assertRaisesRegex(ValueError,"Bad date"): scope["validate_date"]("2025-02-30")
    def test_unknown_type(self):
        files={"entry.py":"import json\ndef main():\n    row=object()\n    print(json.dumps(row))\n"}
        self.assertFalse(d.proposals(files,"entry.py: TypeError: Object of type object is not JSON serializable"))
    def test_conflict(self):
        raw='def test_bad(self):\n    row=Row(-1)\n    with self.assertRaises(ValueError):\n        save(row)\n'
        self.assertTrue(d.conflicts({"test_db.py":raw},"test_bad ValueError"))
    def test_cooldown_no_fake_diagnosis(self):
        from relaycode import debuggers
        from types import SimpleNamespace
        r=Mock()
        r.ordered.return_value=[("groq","m")];r.routes=[("groq","m")];r.wait.return_value=1889
        team=SimpleNamespace(s={},g={},r=r)
        with self.assertRaisesRegex(ValueError,"1889"): debuggers.proposals(team,"",{})
        r.ask.assert_not_called()
        self.assertNotIn("diagnoses",team.g)

class LocalIntegration(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_local_swarm_without_provider(self):
        test=TEST.replace("p=subprocess.run([sys.executable,'cli.py','create','--value','3'],capture_output=True,text=True)","p=run_cli(['create','--value','3'])")
        test=test.replace("class Cases", "def run_cli(args): return subprocess.run([sys.executable,'cli.py']+args,capture_output=True,text=True)\nclass Cases")
        # Include separate valid output assertion so an implementation that merely exits 0 cannot pass.
        test=test.replace("self.assertEqual(p.returncode,0,p.stderr)","self.assertEqual(p.returncode,0,p.stderr)\n        self.assertEqual(p.stdout.strip(),'3')")
        files={"cli.py":CLI,"test_cli.py":test}
        jobs={}
        for f,raw in files.items():
            (self.root/f).write_text(raw)
            jobs[f]=dict(done=digest(raw),role="worker",goal=f,needs=[])
        task="Write a CLI and run unittest tests"
        self.p.state.update(task=task,written=list(files),step=2,swarm=dict(task=task,approved=True,jobs=jobs))
        self.a.learning=False
        team=Swarm(self.a)
        team.save()
        self.a.local_test(automatic=True)
        self.r.ask=Mock(side_effect=AssertionError("No model requests expected"))
        team.command("resume")
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.r.ask.assert_not_called()
        self.assertEqual((self.root/"test_cli.py").read_text(),test)
        self.assertEqual(self.p.state["test_count"],1)

    def test_candidate_serialization_refinement(self):
        model="from dataclasses import dataclass\n@dataclass\nclass Row:\n    x:int\ndef result()->Row: return Row(1)\n"
        entry="import json\nfrom models import result\ndef main():\n    row=result()\n    return 'wrong'\n"
        test="import unittest,json\nfrom entry import main\nclass Cases(unittest.TestCase):\n    def test_json(self): self.assertEqual(json.loads(main()),{\"x\":1})\n"
        files={"models.py":model,"entry.py":entry,"test_entry.py":test}
        jobs={}
        for f,raw in files.items():
            (self.root/f).write_text(raw)
            jobs[f]=dict(done=digest(raw),role="worker",goal=f,needs=[])
        task="Return a Row as JSON"
        self.p.state.update(task=task,written=list(files),step=3,swarm=dict(task=task,approved=True,jobs=jobs))
        self.a.learning=False
        team=Swarm(self.a)
        team.save()
        inputs=trials.capture(self.p)
        base=trials.run(team,inputs,"Baseline")
        team.g["baseline"]=dict(stamp=trials.stamp(inputs),results=base)
        broken=entry.replace("return 'wrong'","return json.dumps(row)")
        self.assertTrue(trials.trial(team,inputs,base,{"entry.py":broken},"Model candidate",charge=True))
        self.assertIn("_relay_asdict(row)",(self.root/"entry.py").read_text())
        self.assertEqual(team.g["attempt"],1)
        self.assertEqual(self.p.state["test_count"],1)

if __name__=="__main__": unittest.main()
