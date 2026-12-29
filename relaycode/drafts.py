"""Select only a requested file from a worker reply. Never execute the reply here."""
import ast
from copy import deepcopy
import re
from .quality import test_file, check_test, reject_copies
from .project import atomic, clean,digest
from . import linkage

LABEL=re.compile(r'(?im)^[ \t]*(?:#{1,6}\s+)?(?:\*\*|__|\x60)?(?:file:\s*)?([\w./-]+\.(?:py|md|json))(?::)?(?:\*\*|__|\x60)?[ \t]*\n(?=[ \t]*\x60{3})')
FENCE=re.compile(r'(?is)^\s*\x60{3}([a-z0-9]*)[ \t]*\n(.*)\n[ \t]*\x60{3}\s*$')


def sections(raw):
    marks=list(LABEL.finditer(raw))
    found={}
    for i,m in enumerate(marks):
        name=m[1]
        if name in found:raise ValueError("Ambiguous duplicate file section "+name)
        region=raw[m.end():marks[i+1].start() if i+1<len(marks) else None]
        match=FENCE.fullmatch(region)
        if not match:raise ValueError("Unclosed or ambiguous section "+name)
        lang=match[1].lower()
        if name.endswith(".py") and lang not in ("","py","python","python3"):
            raise ValueError("Wrong source language for "+name)
        found[name]=match[2].rstrip()+"\n"
    return found


def select(name,raw):
    if name.endswith(".py"):
        try:
            ast.parse(raw)
            return raw
        except SyntaxError:pass
    found=sections(raw)
    if found:
        if name not in found:raise ValueError("Missing assigned section "+name)
        return found[name]
    if name.endswith(".py") and len(re.findall(r'(?m)^\s*\x60{3}',raw))>2:
        raise ValueError("Return one Python block or label each file")
    return raw


def test_source(text):
    """Adapt only plain standalone assertion functions with no fixtures."""
    try:tree=ast.parse(text)
    except SyntaxError:return text
    funcs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name.startswith("test_")]
    if not funcs or any(not isinstance(n,(ast.Import,ast.ImportFrom,ast.FunctionDef)) for n in tree.body):return text
    if any(n.decorator_list or n.args.args or n.args.posonlyargs or n.args.kwonlyargs or n.args.vararg or n.args.kwarg
           or not any(isinstance(s,ast.Assert) for s in ast.walk(n)) for n in funcs):return text
    reserved={"pytest","self","TestGenerated",*(f.name for f in funcs)}
    if any(isinstance(n,ast.Name) and n.id in reserved for n in ast.walk(tree)):return text
    if any(isinstance(n,ast.Import) and any(a.name=="pytest" for a in n.names) or
           isinstance(n,ast.ImportFrom) and n.module=="pytest" for n in tree.body):return text
    tree.body=[n for n in tree.body if n not in funcs]
    for n in funcs:n.args.args.append(ast.arg(arg="self"))
    cls=ast.parse("class TestGenerated(unittest.TestCase): pass").body[0]
    cls.body=funcs
    tree.body.extend([ast.Import(names=[ast.alias(name="unittest")]),cls])
    return ast.unparse(ast.fix_missing_locations(tree))+"\n"


def bind_loop_values(text):
    """Bind simple zero-argument list-comprehension callbacks in recovered tests."""
    edits=[]
    for n in ast.walk(ast.parse(text)):
        if not isinstance(n,ast.ListComp) or len(n.generators)!=1:continue
        fn=n.elt
        target=n.generators[0].target
        if isinstance(fn,ast.Lambda) and isinstance(target,ast.Name) and isinstance(fn.body,ast.Name) and fn.body.id==target.id and ast.unparse(fn.args)=="":
            edits.append((fn,f"lambda {target.id}={target.id}: {target.id}"))
    return linkage.replace(text,edits) if edits else text


def compact(team):
    """Consolidate only unstarted benchmark test jobs without changing completed work."""
    g=team.g
    jobs=g["jobs"]
    if not team.s.get("benchmark40") or g.get("compact41"):return
    tests=[f for f in jobs if test_file(f) or f.startswith("test_") and f.endswith(".md")]
    modules=[f for f in jobs if f.endswith(".py") and f not in tests]
    if not modules or len(modules)>3 or len(tests)<2:return
    goals=[jobs[f].get("goal","") for f in tests]
    if team.s.get("case45") and any(jobs[f].get("exports") or jobs[f].get("imports") for f in tests):return
    if not team.s.get("case45") and jobs.get("README.md",{}).get("done") and len(LABEL.findall(team.p.path("README.md").read_text()))>1:
        raise ValueError("Test bundle available. Run --benchmark "+team.s["case41"]+" --bench-recover first.")
    if any(any(k in jobs[f] for k in ("done","draft","chunks","replacing")) or team.p.path(f).exists() for f in tests):return
    if any(e.get("file") in tests for e in g.get("examples",[])):return
    if any(set(j.get("needs",[])).intersection(tests) and not f.lower().endswith(".md") for f,j in jobs.items() if f not in tests):return
    target=next((f for f in tests if "/" not in f and test_file(f)),"test_suite.py")
    if team.p.path(target).exists() or (target in jobs and target not in tests):return
    for f in tests:jobs.pop(f)
    for j in jobs.values():
        j["needs"]=[d for d in j["needs"] if d not in tests]
        for d in tests:j.get("requires",{}).pop(d,None)
    jobs[target]=dict(role="tester",needs=modules,scenarios=[g[:300] for g in goals],goal="Write 8 distinct unittest tests for the original task, including edge cases and errors. Use public APIs only. Cover: "+" | ".join(goals)[:1500])
    for f,j in jobs.items():
        if f.lower()=="readme.md" and not j.get("done"):j["needs"]=modules[:]
    g["compact41"]=True
    g.pop("approved",None)
    team.save("planned",f"Consolidated {len(tests)} unstarted test jobs into {target}")
    print("Test plan •",len(tests),"pending jobs →",target)


def recover(team):
    """Explicit local-only recovery from a previously generated multi-file README."""
    from . import benchmark
    from .repair import check_document
    g=team.g
    jobs=g.get("jobs",{})
    doc="README.md"
    path=team.p.path(doc)
    if not path.is_file() or not jobs.get(doc,{}).get("done"):return False
    if g.get("state")!="paused" or any(any(k in j for k in ("draft","chunks","replacing")) for j in jobs.values()):return False
    files=benchmark.snapshot(team.p.root)
    for f,j in jobs.items():
        if "done" in j and (f not in files or digest(files[f].decode())!=j["done"]):raise ValueError("External change • "+f)
    parts=sections(files[doc].decode())
    pending=[f for f,j in jobs.items() if "done" not in j]
    if not pending or doc not in parts or not all(test_file(f) and f in parts and f not in files for f in pending):return False
    if set(parts)-jobs.keys():raise ValueError("Bundle contains unplanned files")
    proposed={}
    deps={f:v.decode() for f,v in files.items() if f.endswith(".py") and not test_file(f)}
    for f in pending:
        text=bind_loop_values(parts[f])
        if text!=parts[f]:print("Bound loop variable in callback •",f)
        check_test(f,text,deps)
        reject_copies(text,deps.values())
        proposed[f]=text
    readme=parts[doc]
    readme=re.sub(r"(?ms)^## Installation\n.*?(?=^## |\Z)", "",readme) if "example.com/your-repo" in readme else readme
    readme=re.sub(r"(?ms)^You should see something like:\s*\n\x60{3}.*?\n\x60{3}\s*","",readme)
    readme=re.sub(r"(?ms)^## License\s+Public domain [^\n]+\s*\Z","",readme)
    proposed[doc]=readme.replace("python -m unittest","python3 -m unittest")
    check_document(proposed[doc])
    if not team.a.approve("Run recovered tests and independent checks UNSANDBOXED in disposable copies?",shell=True):return False
    trial={**files,**{f:v.encode() for f,v in proposed.items()}}
    report=benchmark.check(team.s["case41"],trial)
    if not all(r["valid"] for r in report.values()):raise ValueError("Recovery verification failed. Original files retained.")
    if benchmark.snapshot(team.p.root)!=files:raise ValueError("Project changed while testing")
    before=deepcopy(team.s)
    applied=[]
    try:
        for f,raw in proposed.items():
            j=jobs[f]
            j.update(base=j.get("done"),draft=raw,route="local recovery")
            j.pop("halted",None)
            team.apply(f,j)
            applied.append(f)
        team.save("paused","Recovered verified test files from Markdown")
    except BaseException:
        for f in reversed(applied):
            path=team.p.path(f)
            if path.read_bytes()!=proposed[f].encode():
                raise ValueError("Concurrent edit during recovery. Inspect "+f)
            if f in files:atomic(path,files[f].decode())
            else:path.unlink()
        team.s.clear()
        team.s.update(before)
        team.g=team.s["swarm"]
        team.save("paused","Test recovery cancelled, previous files restored")
        raise
    return True


def record(team,path,job,raw):
    if not raw:return
    item=dict(path=path,reason=job["feedback"],route=job.get("route",""),
              excerpt=clean(raw[:24000])[:4000],length=len(raw))
    team.g["rejected41"]=(team.g.get("rejected41",[])+[item])[-6:]


def precheck(team):
    from . import gate43
    return gate43.enforce(team)
