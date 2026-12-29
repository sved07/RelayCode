"""Reproduce failures in accepted modules before revising dependent workers."""
from . import rounds
import ast
import io
import re
import tokenize
from . import trials, ui, scheduler
from .project import digest, clean
from .quality import test_file

def owner(issue, names):
    frames=re.findall(r'File "([^"]+\.py)", line \d+',issue)
    for frame in reversed(frames):
        name=frame.replace("\\","/").split("/")[-1]
        if name in names:
            return name

def sqlite_init(text):
    tree=ast.parse(text)
    uses=any((isinstance(n,ast.Import) and any(a.name=="sqlite3" for a in n.names))
             or (isinstance(n,ast.ImportFrom) and n.module=="sqlite3") for n in ast.walk(tree))
    for n in tree.body:
        if uses and isinstance(n,ast.FunctionDef) and n.name=="init_db" and not n.decorator_list:
            args=n.args.posonlyargs+n.args.args
            return bool(args and args[0].arg in ("path","db_path","database","filename","db_file","database_path")
                        and len(args)-len(n.args.defaults)<=1 and None not in n.args.kw_defaults)
    return False

def quote_table(text,issue):
    """Only change SQL table references in Python string tokens, preserving line layout."""
    if 'sqlite3.OperationalError: near "transaction": syntax error' not in issue:
        return None
    create=r'\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?'
    prefix=create+r'|\b(?:into|from|join|update|references|alter\s+table|drop\s+table\s+(?:if\s+exists\s+)?)\s+'
    pattern=re.compile(r"("+prefix+r")(transaction)\b",re.I)
    lines=text.splitlines(keepends=True)
    found=False
    edits=[]
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type!=tokenize.STRING: continue
        if not re.match(r"""(?is)^[ru]*['"]{1,3}\s*(create|select|update|delete|insert|replace|drop|alter)\b""",t.string):
            continue
        literal=t.string.lstrip("rRuU")
        width=3 if literal.startswith(literal[0]*3) else 1
        start=len(t.string)-len(literal)+width
        sql=t.string[start:-width]
        # Mask SQL comments, literal values and already quoted identifiers.
        mask=re.sub(r"""(?s)'(?:''|[^'])*'|"(?:""|[^"])*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/""",
                    lambda m:"!"*len(m[0]),sql)
        for hit in reversed(list(pattern.finditer(mask))):
            found |= bool(re.match(create+r"transaction\s*\(",mask[hit.start():],re.I))
            left,right=hit.span(2)
            sql=sql[:left]+"["+sql[left:right]+"]"+sql[right:]
        updated=t.string[:start]+sql+t.string[-width:]
        if updated==t.string: continue
        a,b=t.start
        c,d=t.end
        edits.append((sum(map(len,lines[:a-1]))+b,sum(map(len,lines[:c-1]))+d,updated))
    if not found: return None
    for a,b,value in reversed(edits):
        text=text[:a]+value+text[b:]
    ast.parse(text)
    return text

def finish(team):
    g=team.g
    record=g.get("upstream")
    if not record: return
    f=record["path"]
    j=g["jobs"][f]
    path=team.p.path(f)
    target=digest(record["text"])
    current=digest(path.read_bytes().decode())
    if current!=target:
        if current!=j["done"] or trials.stamp(trials.capture(team.p))!=record["base"]:
            raise ValueError("Project changed since the dependency check. Review "+f)
        team.p.seen[path]=current
        result=team.p.tool(dict(action="replace_file",path=f,content=record["text"]),team.a.approve)
        if not result.startswith("Applied edit"): raise ValueError(result)
    if digest(path.read_bytes().decode())!=target: raise ValueError("Write verification failed for "+f)
    j["done"]=target
    for name in record["waiting"]:
        unlock(g["jobs"][name])
    g.pop("upstream")
    g.pop("checked_stamp",None)
    g.pop("baseline",None)
    team.s["step"]=team.s.get("step",0)+1
    ui.note("Dependency repaired   "+f+"   Continuing saved work")
    team.save("running","Verified dependency repair "+f)

def unlock(j):
    for key in ("feedback","halted","same_error","error_key"):
        j.pop(key,None)

def recover(team):
    from .coordination import probe
    g=team.g
    jobs=g["jobs"]
    for name,j in jobs.items():
        if "done" in j or "draft" in j: continue
        msg=j.get("feedback","")
        f=owner(msg,jobs)
        if not f or "done" not in jobs[f] or test_file(f) or "in init_db" not in msg: continue
        files=trials.capture(team.p)
        if not sqlite_init(files[f].decode()): continue
        ui.note("Checking saved failure   "+name+" → "+f)
        error=probe(team,files,[f],g.get("examples",[]))
        if not error:
            unlock(j)
            team.save("running")
        elif owner(error,jobs)==f:
            fix(team,f,error,files,[],[name])
        else:
            raise ValueError("Dependency check failed   "+error[-300:])

def fix(team,f,error,files,modules,waiting):
    from . import coordination,repair,contracts
    g=team.g
    jobs=g["jobs"]
    original=files[f].decode()
    if digest(original)!=jobs[f]["done"]: raise ValueError("External change • "+f)
    ui.note("Checking repair   "+f+"   Blocked "+", ".join(waiting))
    base=trials.stamp(trials.capture(team.p))
    updated=quote_table(original,error)
    if updated and trials.stamp({**files,f:updated.encode()}) in g.get("failed_upstream",[]):
        updated=None
    local_trial=bool(updated)
    rounds.require(team,local_trial)
    if not updated:
        changes,_=repair.model_repairs(team,{f:original},error)
        updated=changes.get(f)
    if not updated or updated==original:
        raise ValueError("No dependency fix available for "+f)
    if sqlite_init(original) and not sqlite_init(updated):
        raise ValueError("Repair removed the database check")
    sources={k:v.decode() for k,v in files.items() if k in jobs and k.endswith(".py")}
    if contracts.violations(dict(sources,**{f:updated}))-contracts.violations(sources):
        raise ValueError("Dependency repair introduced incompatible calls")
    checks=[k for k in jobs if (k==f or k in modules or k in g.get("checked",[]))
            and k in sources and not test_file(k) and re.fullmatch(r"[A-Za-z_]\w*\.py",k)
            and k not in ("setup.py","__main__.py")]
    candidate={**files,f:updated.encode()}
    key=trials.stamp(candidate)
    if key in g.get("failed_upstream",[]): raise ValueError("Duplicate failed dependency repair • "+f)
    problem=coordination.probe(team,candidate,scheduler.order(jobs,checks),g.get("examples",[]))
    rounds.charge(g,local_trial)
    if problem:
        g.setdefault("failed_upstream",[]).append(key)
        g["last_diagnosis"]=clean(problem)[-400:]
        team.save("paused")
        raise ValueError("Dependency trial failed. Files unchanged. "+problem[-240:])
    g["upstream"]=dict(path=f,text=updated,base=base,waiting=waiting)
    team.save("running")
    finish(team)
