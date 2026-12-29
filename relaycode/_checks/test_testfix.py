import unittest
import ast
from relaycode import testfix,trials
import test_repair

class TestHarness(unittest.TestCase):
    def test_fixture_preserves_assertions(self):
        raw="import sys, subprocess\ndef test_cli():\n    result=subprocess.run([sys.executable, '-m', 'cli'],cwd='/tmp')\n    assert result.returncode==0\n"
        fixed=testfix.local({"test_cli.py":raw,"cli.py":"print('ok')"},"test_cli.py: No module named cli")["test_cli.py"]
        trials.check_assertions(raw,fixed)
        self.assertIn("with_name('cli.py')",fixed)
        self.assertIn("cwd='/tmp'",fixed)
    def test_nested_relative(self):
        raw="def f():\n    from .models import Row\n    return Row()"
        self.assertEqual(testfix.imports(raw,{"models.py":""}),raw.replace(".models","models"))
    def test_other_module_untouched(self):
        raw="from .external import foo"
        self.assertEqual(testfix.imports(raw,{"models.py":""}),raw)
    def test_no_evidence(self):
        self.assertEqual(testfix.local({"test_cli.py":"import sys","cli.py":""},"No module named cli"),{})
    def test_audit(self):
        raw="def test_hashable(): pass"
        self.assertTrue(testfix.warnings({"test_x.py":raw},"build a project",{}))
        self.assertFalse(testfix.warnings({"test_x.py":raw},"hashable items",{}))

