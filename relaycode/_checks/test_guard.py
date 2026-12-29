import unittest
from relaycode import guard
from unittest.mock import patch,Mock
class Guards(unittest.TestCase):
    def test_shadow(self):
        self.assertTrue(guard.regression("","from x import f as g\ndef g(): g()"))
        self.assertFalse(guard.regression("","def g(n): return g(n-1) if n else 1"))
    def test_scope(self):
        with self.assertRaises(ValueError): guard.verify(Mock(g={}),{})
    def test_cache(self):
        t=Mock(g={})
        with patch.object(guard,"verify",return_value={"test"}) as run:
            for b in [b"x",b"x",b"y"]: guard.baseline(t,{"a.py":b})
            self.assertEqual(run.call_count,2)
    def test_incomplete(self):
        with patch.object(guard.trials,"run",return_value={"count":7}):
            with self.assertRaises(ValueError): guard.verify(Mock(g={"plan_source":"local inventory"}),{})
    def test_verify_command(self):
        from relaycode.swarm import Swarm
        import test_recovery
        test_recovery.Recovery.setUp(self)
        t=Swarm(self.a)
        t.g=dict(plan_source="local inventory",state="paused",jobs={})
        with patch.object(guard,"verify",return_value=set()) as run:
            t.command("verify")
            run.assert_called_once()
        self.tx.assert_not_called()
