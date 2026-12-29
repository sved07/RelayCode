import unittest
from relaycode import testintent, batches, focused, direct
class IntentTests(unittest.TestCase):
    def test_type(self):
        files={'service.py':'def add(price: str): pass','test_service.py':'from service import add\nimport unittest\nclass T(unittest.TestCase):\n def test_a(self): add(100)\n'}
        self.assertEqual(len(testintent.warnings(files)),1)
    def test_cli(self):
        raw='import unittest\nimport cli\nclass T(unittest.TestCase):\n def test_a(self): self.assertTrue(cli.main())\n'
        with self.assertRaisesRegex(ValueError,'subprocess'):
            batches.merge(dict(source='',groups=0,names=[],total=10),'test_cli.py',raw,False,['cli.py'])
    def test_noop(self):
        with self.assertRaisesRegex(ValueError,'Formatting-only'):
            focused.validate('def main(): return 1','def main():\n    return 1\n')
    def test_target(self):
        self.assertEqual(direct.target({},'test_cli.T.test_a\n File "/tmp/service.py", line 42', ['cli.py','service.py']),'service.py')
