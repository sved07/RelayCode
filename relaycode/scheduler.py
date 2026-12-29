"""Resolve planned local imports without executing or regenerating blocked drafts."""
import ast
import json
import re
from pathlib import Path
from .project import digest,clean
from .quality import test_file
from . import ui

def imports(name,text,jobs):
    result=set()
    for n in ast.walk(ast.parse(text)):
        if isinstance(n,ast.Import):
            mods=[a.name for a in n.names]
        elif isinstance(n,ast.ImportFrom):
            prefix=name.split("/")[:-1]
            if n.level:
                prefix=prefix[:max(0,len(prefix)-n.level+1)]
            else:
                prefix=[]
            base=".".join(prefix+([n.module] if n.module else []))
            mods=[base]+[(base+"." if base else "")+a.name for a in n.names]
        else:
            continue
        for mod in mods:
            parts=mod.split(".")
            for i in range(1,len(parts)+1):
                path="/".join(parts[:i])
                for f in (path+".py",path+"/__init__.py"):
                    if f in jobs and f!=name and not test_file(f):
                        result.add(f)
    return sorted(result)

def edges(j):
    return list(dict.fromkeys(j["needs"]+j.get("imports",[])))

def order(jobs,names):
    pending=set(names)
    result=[]
    while pending:
        ready=[f for f in jobs if f in pending and not pending.intersection(edges(jobs[f]))]
        if not ready:
            # A planner cycle can still be importable. Probe the staged batch.
            ready=[next(f for f in jobs if f in pending)]
        pending.difference_update(ready)
        result.extend(ready)
    return result

def scan(team):
    g=team.g
    jobs=g["jobs"]
    for f,j in jobs.items():
        if "done" in j or not f.endswith(".py"): continue
        if "draft" in j:
            found=imports(f,j["draft"],jobs)
            if found!=j.get("imports",[]):
                j["imports"]=found
                extra=set(found)-set(j["needs"])
                if extra: ui.note("Discovered   "+f+" needs "+", ".join(sorted(extra)))
        elif "imports" not in j:
            # v0.14 kept the traceback even when it discarded the draft.
            missing=re.search(r"No module named ['\"]([\w.]+)['\"]",j.get("feedback",""))
            if missing:
                dep=missing[1].replace(".","/")+".py"
                if dep in jobs and dep!=f and not test_file(dep):
                    j["imports"]=[dep]
    staged={f for f,j in jobs.items() if "draft" in j and "done" not in j}
    todo={f for f,j in jobs.items() if "done" not in j and f not in staged}
    needed=set()
    def visit(f):
        if f not in todo or f in needed: return
        needed.add(f)
        for d in edges(jobs[f]): visit(d)
    for f in staged:
        for d in edges(jobs[f]): visit(d)
    for f in todo:
        for d in jobs[f].get("imports",[]): visit(d)
    while True:
        held={f for f in staged if any(d in todo or d in needed for d in edges(jobs[f]))}
        if held<=needed: break
        needed.update(held)
    held=needed & staged
    blocked=sorted(held)
    if g.get("blocked",[])!=blocked:
        g["blocked"]=blocked
        if blocked: ui.note("Drafts saved   "+", ".join(blocked)+"   Waiting for "+", ".join(sorted(needed & todo)))
        team.save("running")
    return staged-held,needed & todo

def ready(jobs,priority):
    todo={f for f,j in jobs.items() if "done" not in j and "draft" not in j}
    options=priority or todo
    eligible=[f for f in jobs if f in options and not todo.intersection(edges(jobs[f]))]
    if not eligible and options:
        # Prefer a module with satisfied declared prerequisites. The other side
        # of the cycle receives its staged signatures on the next round.
        pick=min((f for f in jobs if f in options),key=lambda f:(
            test_file(f),len(todo.intersection(jobs[f]["needs"])),len(todo.intersection(edges(jobs[f])))))
        ui.note("Cycle detected   Staging "+pick+" first. Keep imports lazy where necessary.")
        return [pick]
    return eligible

def contract(team):
    g=team.g
    return json.dumps(dict(contract=g["contract"],rules=g.get("rules",{}),
        examples=g.get("examples",[]),modules={f:j["goal"] for f,j in g["jobs"].items()
        if f.endswith(".py") and not test_file(f)}),sort_keys=True,indent=2,ensure_ascii=False)+"\n"

def repeat(job,msg):
    key=digest(re.sub(r"\s+"," ",clean(msg)).strip()[-240:])
    job["same_error"]=job.get("same_error",0)+1 if job.get("error_key")==key else 1
    job["error_key"]=key
    if job["same_error"]>=2:
        job["halted"]=True

def examples(rows,jobs):
    """Migrate constructor assertions and isolate explicit database paths."""
    result=[]
    for raw in rows:
        c=dict(raw)
        if c.get("function","")[:1].isupper() and c.get("expect")==c["function"]:
            c["expect_type"]=c.pop("expect")
        from . import endpoints,fixtures
        fixtures.validate(c)
        if c.get("setup"):
            c["setup"]=examples(c["setup"],jobs)
        route=endpoints.slot(c)
        def isolate(arg):
            if isinstance(arg,dict):
                return {k:isolate(v) for k,v in arg.items()}
            if isinstance(arg,list):
                return [isolate(v) for v in arg]
            if not isinstance(arg,str): return arg
            if re.fullmatch(r"@db/[a-f0-9]{12}\.sqlite",arg): return arg
            if arg.lower().endswith((".db",".sqlite",".sqlite3")):
                return "@db/"+digest(arg)[:12]+".sqlite"
            if (chr(92) in arg or chr(0) in arg or re.match(r"(?i)^[a-z][a-z0-9+.-]*:",arg)
                    or re.search(r"(?i)%(?:2e|2f|5c|00|25)",arg)):
                raise ValueError("Unsafe path in acceptance example for "+c["function"])
            if arg.startswith(("/","~","file:")) or ".." in arg.replace(chr(92),"/").split("/") or re.match(r"^[a-zA-Z]:",arg):
                raise ValueError("Unsafe path in acceptance example for "+c["function"])
            return arg
        if route is None:
            c["args"]=isolate(c["args"])
        else:
            i,key=route
            args=list(c["args"])
            item=args[i]
            if key is None:
                args[i]=endpoints.validate(item)
            else:
                args[i]={k:endpoints.validate(v) if k==key else isolate(v) for k,v in item.items()}
            c["args"]=[a if j==i else isolate(a) for j,a in enumerate(args)]
        result.append(c)
    return result

def flat_imports(team,name,text):
    """Normalize only unambiguous sibling imports in standalone drafts."""
    jobs=team.g["jobs"]
    if "/" in name or not name.endswith(".py") or "__init__.py" in jobs or (team.p.root/"__init__.py").exists():
        return text
    lines=text.splitlines(keepends=True)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node,ast.ImportFrom) and node.level==1 and not node.module and all(a.name+".py" in jobs for a in node.names):
            i=node.lineno-1
            if node.end_lineno==node.lineno and "(" not in lines[i]:
                lines[i]=re.sub(r"^(\s*)from\s+\.\s+import\s+",r"\1import ",lines[i])
            continue
        if not isinstance(node,ast.ImportFrom) or node.level!=1 or not node.module:
            continue
        if node.module+".py" not in jobs: continue
        i=node.lineno-1
        lines[i]=re.sub(r"^(\s*from\s+)\.(?=\w)",r"\1",lines[i])
    return "".join(lines)
