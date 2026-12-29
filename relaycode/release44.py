"""Offline replay and supplemental findings. No persisted score changes."""
import ast
import pkgutil
from . import trials
from .project import clean

def conflicts(raw):
    """Recognize literal full snapshots and named removed-path assertions."""
    tree=ast.parse(raw)
    helpers={f.name for f in ast.walk(tree) if isinstance(f,ast.FunctionDef) and
             any(isinstance(n,ast.Return) and isinstance(n.value,ast.Call) and
                 ast.unparse(n.value.func)=="self.repo.commit" and len(n.value.args)==1
                 and len(f.args.args)==2 and ast.unparse(n.value.args[0])==f.args.args[1].arg for n in f.body)}
    for fn in ast.walk(tree):
        if not isinstance(fn,ast.FunctionDef) or not fn.name.startswith("test_"):continue
        snapshots={}
        removed={}
        for n in fn.body:
            if isinstance(n,ast.Assign) and len(n.targets)==1:
                dest=n.targets[0]
                for item in ast.walk(dest):
                    if isinstance(item,ast.Name):
                        snapshots.pop(item.id,None)
                        removed.pop(item.id,None)
                call=n.value
                if not isinstance(call,ast.Call):continue
                name=ast.unparse(call.func)
                if (name=="self.repo.commit" or name in {"self."+x for x in helpers}) and len(call.args)==1:
                    try:
                        entries=ast.literal_eval(call.args[0])
                        if not isinstance(entries,(dict,list,tuple)):continue
                        paths=set(dict(entries))
                        if all(isinstance(x,str) for x in paths):snapshots[ast.unparse(dest)]=paths
                    except (TypeError,ValueError,SyntaxError):continue
                elif (name=="self.repo.diff_groups" and len(call.args)==2 and
                      isinstance(dest,ast.Tuple) and len(dest.elts)==3):
                    a,b=map(ast.unparse,call.args)
                    if a in snapshots and b in snapshots:
                        removed[ast.unparse(dest.elts[2])]=(a,b,snapshots[a]-snapshots[b])
            if not isinstance(n,ast.Expr) or not isinstance(n.value,ast.Call):continue
            call=n.value
            if ast.unparse(call.func)!="self.assertEqual" or len(call.args)!=2:continue
            key=ast.unparse(call.args[0])
            if key not in removed:continue
            a,b,actual=removed[key]
            try:expected=ast.literal_eval(call.args[1])
            except (ValueError,TypeError,SyntaxError):continue
            if isinstance(expected,list) and all(isinstance(i,str) for i in expected) and set(expected)!=actual:
                yield f"{fn.name} line {n.lineno} • {a} to {b} removes {sorted(actual)!r}, assertion expects {expected!r}"


def probe(files):
    name="_relay_boundary44"
    if name+".py" in files:raise ValueError("Reserved check filename")
    copy=dict(files)
    copy[name+".py"]=pkgutil.get_data("relaycode","probe44.py")
    report=trials.run(None,copy,"Proxy boundaries",targets=[name+".Boundary"],approved=True,timeout=30)
    expected={name+".Boundary.test_"+k for k in ("separate_origins","separate_caches","preserve_redirect")}
    missing=expected-set(report["ok"])
    for item in sorted(missing):print("  Unverified •",item.split(".")[-1])
    return not missing and not report["errors"] and not report["skipped"] and report["count"]==3


def audit(root,rows,confirm):
    from . import benchmark as b
    b.report(root,rows)
    if not confirm("Run saved projects and additional loopback checks UNSANDBOXED in temporary copies?"):return
    for name in b.suite(rows):
        if name not in rows:continue
        if rows[name].get("state")!="complete" and name in b.fresh45.CASES:
            print(name,"• awaiting completion")
            continue
        path=root/name
        if path.is_symlink() or not path.is_dir():raise ValueError("Invalid project directory")
        files=b.snapshot(path)
        if trials.stamp(files)!=rows[name].get("stamp"):
            print(name,"• changed files, skipped")
            continue
        print("Replay •",name)
        for f,raw in files.items():
            if name=="versions" and f.startswith("test_") and f.endswith(".py"):
                for finding in conflicts(raw):print("  Review •",clean(f+" • "+finding)[:300])
        report=b.check(name,files)
        for k,score in report.items():
            if not score.get("valid"):print("  Review •",k,"incomplete or failed")
        if name=="proxy":
            if b"urljoin(" in files.get("proxy.py",b""):
                print("  Review request URL construction • enforce the configured origin")
            if not probe(files):print("  Hold proxy release • additional checks failed")
    print("Audit complete. Saved scores and sessions unchanged.")
