import ast
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_paired38
from relaycode import childcheck as c, trials, review

SNIPPET="""import subprocess, sys
from pathlib import Path
def launch():
    return subprocess.run([sys.executable, '-c', 'from app import build; build(Path(sys.argv[1]))', 'src'])
"""

def fix(text):
    return c.fixes({"test_app.py":text},"test_app.py").get("test_app.py")

class Fixture(unittest.TestCase):
    def test_inject(self):
        src=fix(SNIPPET)
        self.assertIsNotNone(src)
        _,node=next(c.launchers(ast.parse(src)))
        self.assertIn("from pathlib import Path",node.value)
        self.assertIn("import sys",node.value)
        self.assertTrue(node.value.endswith("from app import build; build(Path(sys.argv[1]))"))
        self.assertIsNone(fix(src))

    def test_already_imported(self):
        self.assertIsNone(fix(SNIPPET.replace("from app","import sys; from pathlib import Path; from app")))

    def test_no_evidence(self):
        self.assertEqual(c.fixes({"test_app.py":SNIPPET},"other.py"),{})
        self.assertEqual(c.fixes({"app.py":SNIPPET},"app.py"),{})

    def test_safe_scope(self):
        for text in (SNIPPET.replace("'-c'","'-m'"),SNIPPET.replace("sys.executable","'sh'"),
                     SNIPPET.replace("'src'])","'src'], shell=True)"),
                     SNIPPET.replace("from app","Path = str; from app"),
                     SNIPPET.replace("from app","from __future__ import annotations; from app")):
            self.assertIsNone(fix(text))

    def test_assertions(self):
        self.assertIsNone(fix(SNIPPET.replace("return subprocess","assert subprocess")))

    def test_cli(self):
        files={"app.py":"def build():pass"}
        raw=SNIPPET.replace("'-c', 'from app import build; build(Path(sys.argv[1]))'","'-m', 'app'")
        self.assertTrue(c.unexpected_cli(raw,files,"Build a module"))
        self.assertFalse(c.unexpected_cli(raw,files,"Build a CLI"))
        files["app.py"]+="\nif __name__=='__main__':build()"
        self.assertFalse(c.unexpected_cli(raw,files,"Build a module"))

    def test_changed_passes(self):
        old=dict(total=6,passed=5,failed=["x"])
        self.assertFalse(c.compare(old,dict(old,failed=["y"])))
        self.assertTrue(c.compare(old,dict(old,passed=6,failed=[])))

    def test_doc_example(self):
        team=SimpleNamespace(g={"task":"Write README"},s={},p=SimpleNamespace(listing=lambda:[],root=None,state={}))
        with patch.object(review,"snapshot",return_value="unused"):
            for name,warning in [("index.md",False),("app.py",True)]:
                files={"README.md":"example/\n├── "+name+"\n└── sub/","app.py":"pass"}
                self.assertEqual(any("package directory" in msg for _,msg in review.local(team,files)),warning)


class Protection(unittest.TestCase):
    setUp=test_paired38.Pair.setUp
    team=test_paired38.Pair.team
    proposal=test_paired38.Pair.proposal
    trial=test_paired38.Pair.trial
    unchanged=test_paired38.Pair.unchanged

    def test_live_drop(self):
        t=self.team()
        t.s["case41"]="scheduler"
        ok=dict(total=6,passed=6,failed=[])
        with patch.object(c,"evidence",side_effect=[ok,ok,dict(ok,passed=5,failed=["lost"])]):
            self.assertFalse(self.trial(t))
        self.unchanged(t)

    def test_cosmetic(self):
        t=self.team()
        files=trials.capture(t.p)
        with patch.object(trials,"run") as run:
            self.assertFalse(trials.trial(t,files,{},{"router.py":"# comment\n"+files["router.py"].decode()},"format"))
            run.assert_not_called()
