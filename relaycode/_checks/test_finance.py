"""Offline provider replay. Workers create real modules in an isolated temporary project."""
import json
import unittest
import test_recovery
from test_swarm import job,reply
from relaycode.swarm import Swarm

SOURCE={
"validation.py":"""def amount(n):
    if n<=0:
        raise ValueError('positive amounts only')
    return n
""",
"ledger.py":"""import sqlite3
from contextlib import closing
from validation import amount

def post(path,kind,value):
    signed=amount(value)*(-1 if kind=='expense' else 1)
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS ledger(value INTEGER)')
            db.execute('INSERT INTO ledger VALUES(?)',(signed,))
            return db.execute('SELECT SUM(value) FROM ledger').fetchone()[0]
""",
"cli.py":"""import sys
from ledger import post

if __name__=='__main__':
    print(post(sys.argv[1],sys.argv[2],int(sys.argv[3])))
""",
"test_finance_cli.py":"""import unittest,sys,tempfile,subprocess
from pathlib import Path

class CLI(unittest.TestCase):
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            command=[sys.executable,'cli.py',str(Path(td)/'temp.db')]
            def cli(*args):
                return subprocess.check_output(command+list(args),text=True).strip()
            self.assertEqual(cli('income','500'),'500')
            self.assertEqual(cli('expense','300'),'200')
""",
"test_amount.py":"""import unittest
from validation import amount

class Amounts(unittest.TestCase):
    def test_zero(self):
        self.assertRaises(ValueError,amount,0)
    def test_negative(self):
        self.assertRaises(ValueError,amount,-1)
    def test_positive(self):
        self.assertEqual(amount(12),12)
""",
"README.md":"# Ledger\n\nTry python3 cli.py demo.db income 500.\n"
}

class Finance(unittest.TestCase):
    setUp=test_recovery.Recovery.setUp

    def test_sqlite_cli_pipeline(self):
        task="Build a Python CLI using SQLite for income and expense tracking. Run 4 tests with CLI subprocesses."
        rules={"amount":"positive integer input","expense":"store expenses as negative values"}
        plan=dict(contract="post(path,kind,value) returns balance. cli.py path kind value",
            rules=rules,examples=[dict(file="validation.py",function="amount",args=[0],raises="ValueError")],
            jobs=[job("test_amount.py","validation.py"),job("validation.py"),job("ledger.py","validation.py"),
                  job("cli.py","ledger.py"),job("test_finance_cli.py","cli.py"),job("README.md","cli.py")])
        self.p.state.update(pending="",review_mode="local")
        self.a.learning=False
        calls=[]
        def respond(provider,body):
            data=json.loads(body["messages"][-1]["content"])
            if "path" not in data:
                return reply(json.dumps(plan))
            name=data["path"]
            calls.append(name)
            self.assertEqual(data["rules"],rules)
            if name.startswith("test_"):
                self.assertTrue((self.root/"cli.py").exists())
            if name=="ledger.py" and not data.get("feedback"):
                return reply(SOURCE[name].replace("amount","amount_not_defined"))
            return reply(SOURCE[name])
        self.tx.side_effect=respond
        team=Swarm(self.a)
        team.command(task)
        self.assertEqual(team.g["state"],"complete",self.log.getvalue())
        self.assertEqual(self.p.state["test_count"],4)
        self.assertEqual(calls.count("ledger.py"),2)
        self.assertEqual(team.g["jobs"]["ledger.py"]["rejected"],1)
        self.assertEqual(team.g["checked"],["validation.py","ledger.py","cli.py"])
        self.assertFalse(list(self.root.glob("*.db")))
