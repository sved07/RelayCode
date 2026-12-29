import io,json,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from relaycode import benchmark as b,fresh45

class Fresh(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.args=SimpleNamespace(directory=str(self.root),benchmark="fresh",approvals="shell",bench_check=False,bench_recover=False)
        out=redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__,None,None,None)

    def run_suite(self):
        with patch.object(b,"execute") as execute:
            b.main(self.args,None,lambda _:True)
            return [args.args[1] for args in execute.call_args_list]

    def test_distinct(self):
        self.assertEqual(self.run_suite(),list(fresh45.CASES))
        self.assertFalse(set(fresh45.CASES)&set(b.CASES))
        for name,path in fresh45.MODULES.items():self.assertIn(path,b.contract(name))

    def test_old(self):
        self.args.benchmark="all"
        self.assertEqual(self.run_suite(),list(b.CASES))

    def test_no_mixing(self):
        b.save(self.root,{"expr":dict(state="paused",attempts=0,requests=0,measured=0)})
        data=json.loads((self.root/"relay-results.json").read_text())
        self.assertEqual(data["suite"],fresh45.VERSION)
        self.args.benchmark="all"
        with self.assertRaises(ValueError):self.run_suite()

    def test_no_recovery(self):
        self.args.bench_recover=True
        with self.assertRaises(ValueError):self.run_suite()

    def test_no_early_feedback(self):
        with self.assertRaises(ValueError):b.check("jobs",{},early=True)

    def test_no_unrelated_tests(self):
        files={"expression.py":b"def evaluate(text):return int(text)\n"}
        for invoke in [False,True]:
            src="import unittest,expression\nclass T(unittest.TestCase):\n"
            for i in range(8):
                actual=f"expression.evaluate('{i}')" if invoke else str(i)
                src+=f"    def test_{i}(self):self.assertEqual({actual},{i})\n"
            files["test_public.py"]=src.encode()
            row=b.check("expr",files)
            self.assertEqual(row["tests"]["exercised"],8 if invoke else 0)
            self.assertEqual(row["tests"]["valid"],invoke)
            self.assertFalse(row["acceptance"]["valid"])
            self.assertEqual(row["acceptance"]["total"],8)

    def test_wrong_project(self):
        with self.assertRaises(ValueError):b.suite({"proxy":{},"limiter":{}})

    def test_no_partial_credit(self):
        row=dict(state="complete",unchanged=True,readme=True,review_issues=0,
                 tests=dict(valid=True),acceptance=dict(valid=False),requests=3,attempts=3,measured=3,tokens=50)
        self.assertFalse(b.eligible(row))
