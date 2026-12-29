"""Audit test launchers using syntax only. Never import the generated project here."""
import ast
import re
from pathlib import Path

from . import linkage, rounds, trials
from .project import digest
from .quality import test_file

MODULES={"pathlib","sys","os","json","tempfile","datetime","csv","io","time","shutil"}
SYMBOLS={"pathlib":{"Path","PurePath"},"tempfile":{"TemporaryDirectory","NamedTemporaryFile"},
         "datetime":{"datetime","date","timedelta"},"io":{"StringIO","BytesIO"}}


def imports(tree):
    result={}
    for node in tree.body:
        if isinstance(node,ast.ImportFrom) and not node.level:
            for a in node.names:
                if a.name in SYMBOLS.get(node.module,set()) and not a.asname:
                    result[a.name]=f"from {node.module} import {a.name}"
        if isinstance(node,ast.Import):
            for a in node.names:
                if a.name in MODULES and not a.asname:result[a.name]="import "+a.name
    return result


def launchers(tree):
    for node in ast.walk(tree):
        if not isinstance(node,ast.Call) or not node.args:continue
        if ast.unparse(node.func) not in ("subprocess.run","subprocess.check_call","subprocess.check_output","subprocess.Popen"):continue
        if any(k.arg in (None,"shell","executable") for k in node.keywords):continue
        argv=node.args[0]
        if not isinstance(argv,(ast.List,ast.Tuple)) or len(argv.elts)<3:continue
        exe,flag,code=argv.elts[:3]
        if ast.unparse(exe)!="sys.executable" or not isinstance(flag,ast.Constant):continue
        if isinstance(code,ast.Constant) and isinstance(code.value,str):yield flag.value,code


def missing(source,parent):
    """Only ordinary import-and-call snippets without local scopes or dynamic bindings."""
    try:tree=ast.parse(source)
    except (SyntaxError,ValueError):return []
    bound=set()
    used=set()
    for n in tree.body:
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            if isinstance(n,ast.ImportFrom) and n.module=="__future__":return []
            for a in n.names:
                if a.name=="*":return []
                bound.add(a.asname or a.name.split(".")[0])
        elif isinstance(n,ast.Expr) and isinstance(n.value,ast.Call):
            for sub in ast.walk(n):
                if isinstance(sub,(ast.Lambda,ast.comprehension,ast.NamedExpr)):return []
                if isinstance(sub,ast.Name):
                    if sub.id in {"eval","exec","globals","locals","__import__"}:return []
                    used.add(sub.id)
        else:return []
    return sorted((used-bound)&parent.keys())


def fixes(files,log):
    result={}
    for path,text in files.items():
        if not test_file(path) or Path(path).name not in log:continue
        tree=ast.parse(text)
        parent=imports(tree)
        edits=[]
        for flag,node in launchers(tree):
            if flag!="-c":continue
            names=missing(node.value,parent)
            if not names:continue
            new="\n".join(parent[n] for n in names)+"\n"+node.value
            compile(new,"<test child>","exec")
            edits.append((node,repr(new)))
        if edits:
            updated=linkage.replace(text,edits)
            try:trials.check_assertions(text,updated)
            except ValueError:continue
            result[path]=updated
    return result


def unexpected_cli(source,files,task):
    if re.search(r"(?i)\b(cli|command.line|terminal|subprocess|entry point)\b|python3?\s+-m",task):return []
    notes=[]
    for flag,node in launchers(ast.parse(source)):
        if flag!="-m" or not node.value.isidentifier():continue
        module=node.value+".py"
        if module not in files:continue
        tree=ast.parse(files[module])
        if not any(isinstance(n,ast.If) and "__name__" in ast.unparse(n.test) and "__main__" in ast.unparse(n.test) for n in tree.body):
            notes.append(f"line {node.lineno} launches {module} as a CLI without a requested entry point. Exercise its public functions.")
    return notes


def evidence(team,files,label):
    from . import benchmark
    name=team.s["case41"]
    if not team.a.approve("Run independent checks UNSANDBOXED in a temporary copy • "+label+"?",shell=True):
        raise ValueError("Independent checks declined")
    sources={f:v for f,v in files.items() if not test_file(f)}
    report=benchmark.check(name,sources,early=True)["acceptance"]
    if ("error" in report or report.get("skipped") or report["passed"]+len(report["failed"])!=report["total"]
            or (not report["failed"] and not report["valid"])):
        raise ValueError("Incomplete independent verification")
    return report


def compare(before,after):
    return (after["total"]==before["total"] and set(after["failed"])<=set(before["failed"])
            and after["passed"]>=before["passed"])


def recover(team):
    g=team.g
    jobs=g.get("jobs",{})
    if g.get("state")!="paused" or not jobs or any("done" not in j or "draft" in j for j in jobs.values()):return False
    if any(g.get(k) for k in ("candidate","promoting","queue","interface_work","held_examples")):return False
    files=trials.capture(team.p)
    for f,j in jobs.items():
        if f not in files or digest(files[f].decode())!=j["done"]:raise ValueError("External change • "+f)
    src={f:files[f].decode() for f in jobs if test_file(f)}
    if not fixes(src,"\n".join(src)):return False
    rounds.require(team,True)
    base=trials.run(team,files,"Fixture baseline")
    log="\n".join(i+"\n"+trace for i,trace in base["errors"])
    changes=fixes(src,log)
    if not changes:return False
    print("Test fixture • supply missing child interpreter imports")
    team.targets=[]
    g["baseline"]=dict(stamp=trials.stamp(files),results=base)
    try:
        return trials.trial(team,files,base,changes,"Import missing names inside the test subprocess",
                            charge="local",refine=False)
    finally:team.save("paused")
