import unittest
from relaycode.semantic import proposals
class SemanticTests(unittest.TestCase):
    def test_message(self):
        src='def validate(x):\n    if not x: raise ValueError("bad")\n'
        p=proposals({'v.py':src}, 'AssertionError: "required value" not found in \'bad\'')
        self.assertEqual(len(p),1)
        self.assertIn('if not x:',p[0][0]['v.py'])
        self.assertIn('required value',p[0][0]['v.py'])
    def test_ambiguous(self):
        src='raise ValueError("bad")\n'
        self.assertFalse(proposals({'a.py':src,'b.py':src}, 'AssertionError: "required value" not found in \'bad\''))
