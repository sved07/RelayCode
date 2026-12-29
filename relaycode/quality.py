"""Static checks only. Project imports happen in the approved test subprocess."""
import ast
import json
import re
from pathlib import Path
from .project import digest,clean

class Unavailable(Exception):
    """No draft was returned."""

def test_file(name):
    return Path(name).name.startswith("test_") and name.endswith(".py")

def cases(tree):
    bases={"TestCase","IsolatedAsyncioTestCase"}
    for n in tree.body:
        if isinstance(n,ast.ImportFrom) and n.module=="unittest":
            bases.update(a.asname or a.name for a in n.names if a.name in bases)
    for cls in tree.body:
        if isinstance(cls,ast.ClassDef) and any(ast.unparse(b).split(".")[-1] in bases for b in cls.bases):
            bases.add(cls.name)
            for m in cls.body:
                if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef)) and m.name.startswith("test"):
                    yield cls.name,m

def check_test(name,text,dependencies=()):
    tree=ast.parse(text)
    methods=list(cases(tree))
    if not methods:
        raise ValueError("Write a unittest.TestCase with test_* methods. Import the implementation.")
    seen=set()
    for cls,m in methods:
        if (cls,m.name) in seen:
            raise ValueError("Duplicate test method "+m.name)
        seen.add((cls,m.name))
        if not any(isinstance(n,(ast.Call,ast.Assert,ast.Raise)) for n in ast.walk(m)):
            raise ValueError("Empty test method "+m.name)
    exports=set()
    for f in dependencies:
        if f.endswith(".py") and not test_file(f):
            exports.add(Path(f).stem)
    if exports:
        imported=set()
        for n in ast.walk(tree):
            if isinstance(n,ast.ImportFrom) and n.module:
                imported.add(n.module.split(".")[-1])
            if isinstance(n,ast.Import):
                imported.update(a.name.split(".")[-1] for a in n.names)
        if not (exports & imported) and not re.search(r"subprocess|HTTPConnection|urlopen|importlib",text):
            raise ValueError("Import and exercise the assigned modules: "+", ".join(sorted(exports)))
    if not any(isinstance(n,ast.Assert) or isinstance(n,ast.Call) and
               ast.unparse(n.func).split(".")[-1].startswith(("assert","fail")) for n in ast.walk(tree)):
        raise ValueError("Include meaningful unittest assertions")

def recover(team):
    jobs=team.g["jobs"]
    for f,j in jobs.items():
        if not test_file(f) or "done" not in j or "draft" in j:
            continue
        text=team.p.path(f).read_bytes().decode()
        if digest(text)!=j["done"]:
            raise ValueError(f+" changed externally. Review before replanning.")
        tree=ast.parse(text)
        # Do not regenerate unfamiliar discovery hooks or existing test functions.
        if any(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and
               (n.name.startswith("test") or n.name=="load_tests") for n in ast.walk(tree)):
            continue
        if "TestCase" in text or "TestSuite" in text:
            continue
        print("Reopening •",f,"• no test definitions")
        j["replacing"]=j.pop("done")
        j["feedback"]="The old file contains no tests. Write real unittest cases importing the assigned modules."
        team.s.pop("tested",None)
        team.g.pop("audit",None)
        team.save("running","Missing tests • "+f)

def decode_object(raw):
    if not isinstance(raw,str) or not raw.strip():
        raise ValueError("Missing response")
    # Accept one JSON document with optional prose or fences, never partial edits.
    first=raw.find("{")
    if first<0 or "[" in raw[:first]:
        raise ValueError("Expected JSON object")
    obj,end=json.JSONDecoder().raw_decode(raw,first)
    if any(c in raw[end:] for c in "{}[]"):
        raise ValueError("Multiple or incomplete JSON objects")
    return obj

def fixture_change(before,after,log):
    """Allow a single port assignment correction in a failing setup helper."""
    if "setUpClass" not in log or "server" not in log.lower():
        return False
    left,right=before.splitlines(),after.splitlines()
    if len(left)!=len(right):
        return False
    changed=[i for i,(a,b) in enumerate(zip(left,right),1) if a!=b]
    if len(changed)!=1:
        return False
    line=changed[0]
    a,b=left[line-1],right[line-1]
    match=re.fullmatch(r"(\s*(?:(?:cls|self)\.)?\w*port\s*=\s*).+",a,re.I)
    if not match or not b.startswith(match[1]):
        return False
    if not re.fullmatch(r"(?:(?:cls|self)\.)?\w+\.(server_port|server_address\[1\])",b[len(match[1]):]):
        return False
    for tree in (ast.parse(before),ast.parse(after)):
        owners=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
                and n.lineno<=line<=n.end_lineno]
        if not owners or any(n.name not in ("setUpClass","run_server","start_server","setUp") for n in owners):
            return False
        if not any(isinstance(n,ast.Assign) and n.lineno==line==n.end_lineno for n in ast.walk(tree)):
            return False
    return True

def reject_copies(text,dependencies):
    """Reject full top-level definitions duplicated from assigned sources."""
    kinds=(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)
    def defs(raw):
        return {ast.dump(n):n.name for n in ast.parse(raw).body if isinstance(n,kinds)}
    here=defs(text)
    for raw in dependencies:
        for key in defs(raw):
            if key in here:
                raise ValueError("Import rather than duplicate dependency definition "+here[key])
