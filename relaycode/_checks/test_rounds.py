import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from relaycode import rounds,diagnostics
from test_diagnostics import CLI,WRAPPED

class Rounds(unittest.TestCase):
    def setUp(self):
        self.t=SimpleNamespace(s={"repair_limit":8,"swarm_budget":100},g={"attempt":8},p=Mock())
    def test_upgrade(self):
        self.assertTrue(rounds.available(self.t,True))
        self.assertFalse(rounds.available(self.t,False))
        rounds.charge(self.t.g,True)
        self.assertEqual(rounds.used(self.t.g,False),8)
        self.assertEqual(rounds.used(self.t.g,True),1)
    def test_raise(self):
        rounds.configure(self.t,"repairs 20")
        rounds.configure(self.t,"repairs local +5")
        rounds.configure(self.t,"repairs model +3")
        self.assertEqual(self.t.s,dict(repair_limit=23,local_limit=17,swarm_budget=100))
    def test_zero(self):
        rounds.configure(self.t,"repairs 0")
        self.assertFalse(rounds.available(self.t,True))
        rounds.configure(self.t,"repairs local +2")
        self.assertTrue(rounds.available(self.t,True))
        self.assertFalse(rounds.available(self.t,False))
    def test_invalid(self):
        for cmd in ("repairs -1","repairs model x","repairs test 1","repairs 1000001"):
            with self.assertRaises(ValueError): rounds.configure(self.t,cmd)
    def test_readme(self):
        notes=diagnostics.readme_issues({"cli.py":CLI},"python3 -m pkg.cli create --oops 3\npython3 cli.py remove")
        self.assertEqual(len(notes),3)
        self.assertFalse(diagnostics.readme_issues({"cli.py":CLI},"python3 cli.py create 3"))
    def test_joint(self):
        raw=CLI.replace("def execute(args): print(args.value)","def _db_path(): return 'a.db'\ndef execute(args): print(_db_path())\ndef read(): return _db_path()")
        files={"cli.py":raw,"db.py":'def init_db(path):\n    conn.execute("CREATE TABLE IF NOT EXISTS data (x)")\n',"test_cli.py":WRAPPED}
        changes=diagnostics.proposals(files,"test_cli.py unrecognized arguments: --value\ncli.py sqlite3.OperationalError: no such table: data")
        self.assertEqual(len(changes),3)
        self.assertIn("--value",changes[0][0]["cli.py"])
        self.assertIn("_relay_init_db",changes[0][0]["cli.py"])
