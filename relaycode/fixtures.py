"""Explicit same-module setup for stateful acceptance examples."""
import re
import json

def db_env(rules):
    text=" ".join(str(v) for v in rules.values())
    return sorted(set(re.findall(r"\b[A-Z][A-Z0-9_]*_DB_PATH\b",text)))

def validate(row):
    steps=row.get("setup",[])
    if not isinstance(steps,list) or len(steps)>8: raise ValueError("Use up to eight setup calls")
    for step in steps:
        if (not isinstance(step,dict) or not {"function","args"}<=set(step)<={"function","args","save"}
                or not isinstance(step["args"],list) or not isinstance(step["function"],str)
                or not step["function"].isidentifier() or step["function"].startswith("_")):
            raise ValueError("Setup requires public function and args")

def edit(team,arg):
    from . import coordination,scheduler
    g=team.g
    parts=arg.split(maxsplit=2)
    if len(parts)!=3 or not parts[1].isdigit() or not 1<=int(parts[1])<=len(g.get("examples",[])):
        raise ValueError("Use /swarm fixture N JSON_ARRAY with an active example number")
    if g.get("state")!="paused": raise ValueError("Pause before changing setup")
    i=int(parts[1])-1
    rows=list(g["examples"])
    rows[i]=dict(rows[i],setup=json.loads(parts[2]))
    replace_examples(team,rows)
    print("Updated setup. Expected result unchanged.")

def replace_examples(team,rows):
    from . import coordination,scheduler
    g=team.g
    coordination.rules(dict(rules=g.get("rules",{}),examples=rows),g["jobs"])
    updated=scheduler.examples(rows,g["jobs"])
    work=g.get("interface_work")
    if work:
        from . import trials,reconcile
        files=coordination.current(team)
        files.update({f:j["draft"] for f,j in g["jobs"].items() if "draft" in j and "done" not in j})
        scope={f:files[f] for f in work["scope"] if f in files}
        base=trials.stamp(trials.capture(team.p))
        if work["id"]!=reconcile.snapshot_id(base,scope,g):
            raise ValueError("Project changed. Check /swarm audit before editing fixtures")
        work.update(id=reconcile.snapshot_id(base,scope,dict(g,examples=updated)),runtime="",local_pending=True,reprobe=True)
    g["examples"]=updated
    for key in ("checked_stamp","audit","independent"): g.pop(key,None)
    team.p.save()

def references(value):
    if isinstance(value,(list,dict)):
        for v in value if isinstance(value,list) else value.values():
            yield from references(v)
    elif isinstance(value,str) and value.startswith("@ref/"):
        m=re.fullmatch(r"@ref/([A-Za-z]\w*)(?:\.[A-Za-z]\w*)?",value)
        if not m: raise ValueError("Expected @ref/name or @ref/name.field")
        yield m[1]

def ordered(row):
    """Stable topological order within one example. No implicit cross-case state."""
    steps=row.get("setup",[])
    names={}
    for i,s in enumerate(steps):
        if "save" in s:
            name=s["save"]
            if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z]\w*",name) or name in names:
                raise ValueError("Invalid or duplicate fixture name")
            names[name]=i
    deps=[]
    for s in [*steps,row]:
        refs=set(references(s["args"]))
        if refs-names.keys(): raise ValueError("Unknown fixture reference "+sorted(refs-names.keys())[0])
        deps.append({names[r] for r in refs})
    pending=set(range(len(steps)))
    result=[]
    while pending:
        i=next((k for k in sorted(pending) if not deps[k]&pending),None)
        if i is None: raise ValueError("Cyclic fixture references")
        pending.remove(i)
        result.append(steps[i])
    return result

def checkout(row):
    args=row.get("args",[])
    return (row.get("function")=="checkout_book" and not row.get("setup") and
            "raises" not in row and len(args)>=2 and type(args[0]) is int and
            type(args[1]) is int and args[:2]==[1,1] and
            isinstance(row.get("expect"),dict) and
            row["expect"].get("borrower_id")==1 and row["expect"].get("book_id")==1 and
            "loan_id" in row["expect"] and not {"error","errors","detail"}&row["expect"].keys())

def prepare(rows,env):
    """Only infer an empty borrower prerequisite for the known library contract."""
    created=set()
    explicit=set()
    for row in rows:
        f=row["file"]
        if "raises" in row: continue
        if row["function"]=="add_book": created.add(f)
        if "borrower" in row["function"] or any("borrower" in s["function"] for s in row.get("setup",[])):
            explicit.add(f)
        if checkout(row) and f in created and f not in explicit and "LIBRARY_DB_PATH" in env:
            row["_borrower"]=True

RUNTIME=r"""
def fixture_error(reason):
    raise ValueError("FIXTURE_BLOCKED "+reason)

def supply_borrower(storage,fn,args):
    import sqlite3,contextlib
    params=list(inspect.signature(fn).parameters)
    if params[:2]!=["book_id","borrower_id"]:
        fixture_error("Verify checkout argument names or use /swarm fixture")
    path=os.path.join(storage,"LIBRARY_DB_PATH.sqlite")
    if not os.path.isfile(path) or os.path.islink(path) or os.path.dirname(os.path.realpath(path))!=os.path.realpath(storage):
        fixture_error("Expected a temporary library database")
    try:
        with contextlib.closing(sqlite3.connect(path,timeout=1)) as db,db:
            cols={r[1]:(r[2].upper(),r[5]) for r in db.execute("PRAGMA table_info(borrowers)")}
            if cols!={"id":("INTEGER",1),"name":("TEXT",0),"email":("TEXT",0)}:
                fixture_error("Unknown borrower schema. Provide explicit setup")
            if not db.execute("SELECT 1 FROM books WHERE id=?",(args[0],)).fetchone():
                fixture_error("Required book missing after add_book")
            if db.execute("SELECT 1 FROM borrowers WHERE id=?",(args[1],)).fetchone(): return
            if db.execute("SELECT 1 FROM borrowers").fetchone():
                fixture_error("Ambiguous borrower ID")
            new=db.execute("INSERT INTO borrowers(name,email) VALUES (?,?)",("Test Reader","reader@example.invalid")).lastrowid
            if new!=args[1]: fixture_error("Borrower ID differs. Use an explicit @ref")
    except sqlite3.Error as exc:
        fixture_error("Borrower setup failed: "+str(exc))
"""

def preflight(team):
    """Run only the matching trial's examples, with no debugger or promotion."""
    from . import coordination,reconcile,scheduler,trials,ui
    from .project import clean,digest
    g=team.g
    work=g.get("interface_work",{})
    if g.get("state")!="paused" or not work.get("scope"):
        raise ValueError("Preflight requires a paused interface repair")
    files=trials.capture(team.p)
    scope={}
    for f in work["scope"]:
        j=g["jobs"][f]
        if "done" in j:
            if f not in files or digest(files[f].decode())!=j["done"]:
                raise ValueError("Changed dependency • "+f)
            scope[f]=files[f].decode()
        else:
            scope[f]=j["draft"]
    if work["id"]!=reconcile.snapshot_id(trials.stamp(files),scope,g):
        raise ValueError("Trial snapshot changed. Review /swarm audit")
    scope.update(work["changes"])
    files.update({f:s.encode() for f,s in scope.items()})
    rows=[c for c in g.get("examples",[]) if c["file"] in scope]
    issue=coordination.probe(team,files,scheduler.order(g["jobs"],scope),rows)
    if issue:
        last=clean(issue).strip().splitlines()[-1]
        if last.startswith("AssertionError: Outcome disagrees with example"):
            ui.note("Preflight failed • "+last[16:][:650])
            if " unexpected fields " in last:
                ui.note("Review /swarm examples. If the contract permits extra fields, use /swarm match N allow FIELD:TYPE")
        else:
            ui.note("Preflight failed • "+clean(issue)[-650:])
    else:
        ui.note(f"Preflight passed • {len(rows)} examples • draft unchanged. Use /resume.")

def match(team,arg):
    """Only explicit CLI choices may change an existing exact expectation."""
    g=team.g
    args=arg.split()
    rows=list(g.get("examples",[]))
    if g.get("state")!="paused" or len(args)<3 or not args[1].isdigit() or not 1<=int(args[1])<=len(rows):
        raise ValueError("Use /swarm match N exact|contains|allow FIELD:TYPE while paused")
    index=int(args[1])-1
    row=rows[index].copy()
    if row.get("match","exact") not in ("exact","contains","allow") or not isinstance(row.get("expect"),dict):
        raise ValueError("Choose an example with an expected object")
    mode=args[2]
    row.pop("extra_fields",None)
    if mode=="allow" and args[3:]:
        fields={}
        for token in args[3:]:
            key,_,kind=token.partition(":")
            if not key.isidentifier() or key in fields: raise ValueError("Use unique FIELD:TYPE pairs")
            fields[key]=kind
        row["extra_fields"]=fields
    elif mode not in ("exact","contains") or len(args)!=3:
        raise ValueError("Use exact, contains or allow FIELD:TYPE")
    row["match"]=mode
    if row==rows[index]: return print("Match unchanged")
    rows[index]=row
    replace_examples(team,rows)
    print("Saved",row["function"],mode,"• /swarm preflight to verify locally")
