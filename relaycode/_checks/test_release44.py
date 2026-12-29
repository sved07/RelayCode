import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
from relaycode import usage44, release44, terminal, benchmark

class Release(unittest.TestCase):
    def test_sum(self):
        self.assertEqual(usage44.total(dict(usage=dict(prompt_tokens=3,completion_tokens=7))),10)

    def test_total_has_priority(self):
        self.assertEqual(usage44.total(dict(usage=dict(total_tokens=9,prompt_tokens=8,completion_tokens=8))),9)

    def test_partial(self):
        for v in [None,False,0,-1,3.5,"7"]:
            self.assertIsNone(usage44.total(dict(usage=dict(total_tokens=v))))
        self.assertIsNone(usage44.total(dict(usage=dict(prompt_tokens=1))))

    def test_stream_retains_measured_count(self):
        r=terminal.assemble([b'data: {"choices":[{"finish_reason":"stop"}],"x_groq":{"usage":{"total_tokens":21}}}',
                             b'data: {"usage":{"prompt_tokens":3}}',b'data: [DONE]'])
        self.assertEqual(usage44.total(r),21)

    def test_meter(self):
        with tempfile.TemporaryDirectory() as d:
            replies=iter([{},dict(x_groq=dict(usage=dict(total_tokens=5))),dict(usage=dict(prompt_tokens=3,completion_tokens=2))])
            m=benchmark.Meter(Path(d),"case",lambda *_:next(replies))
            for _ in range(3):m("provider",{})
            self.assertEqual(m.totals(),(3,2,10))

    def test_endpoints(self):
        src="""def test_delta(self):
    a=self.repo.commit({'file':b'a'})
    b=self.repo.commit({'file':b'b','mid':b'b'})
    c=self.repo.commit({'file':b'b'})
    x,y,z=self.repo.diff_groups(a,c)
    self.assertEqual(z,['mid'])
"""
        self.assertEqual(len(list(release44.conflicts(src))),1)
        self.assertFalse(list(release44.conflicts(src.replace("a,c","b,c"))))
        self.assertFalse(list(release44.conflicts(src.replace("a,c","unknown,c"))))

    def test_missing_probe_not_pass(self):
        with patch.object(release44.trials,"run",return_value=dict(ok=[],count=0,errors=[],skipped=[])),patch("builtins.print"):
            self.assertFalse(release44.probe({}))

    def test_refuse_reserved(self):
        with self.assertRaises(ValueError):release44.probe({"_relay_boundary44.py":b""})

    def test_audit_declined(self):
        with patch.object(benchmark,"report"),patch.object(benchmark,"check") as check:
            release44.audit(Path("."),{"proxy":{}},lambda _:False)
            check.assert_not_called()
