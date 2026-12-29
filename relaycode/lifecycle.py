"""Conservative local checks for resource ownership in generated Python projects."""
import ast
import re
from collections import Counter
from . import linkage,trials,ui,rounds
from .project import clean,digest

GUIDE="""
Agree on resource ownership before coding. Document in rules whether a server factory starts its own serving loop. Start exactly once, bind port zero in HTTP tests, set finite client timeouts, close responses including HTTP errors, shut down once and close the socket. Never rely on earlier test methods for data. SQLite connection caches must respect database path changes and closed handles. Specify row, model and wire representations, date conversions, partial update validation and exception types. Verify them against the dependencies."""

def factories(files):
    result=set()
    for name,raw in files.items():
        if "/" in name or not name.endswith(".py"): continue
        for fn in ast.parse(raw).body:
            if not isinstance(fn,ast.FunctionDef): continue
            threads={}
            started=set()
            for stmt in fn.body:
                if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.value,ast.Call):
                    call=stmt.value
                    if ast.unparse(call.func) in ("threading.Thread","Thread"):
                        for kw in call.keywords:
                            if kw.arg=="target" and isinstance(kw.value,ast.Attribute) and kw.value.attr=="serve_forever":
                                threads[ast.unparse(stmt.targets[0])]=ast.unparse(kw.value.value)
                if isinstance(stmt,ast.Expr) and isinstance(stmt.value,ast.Call):
                    method=stmt.value.func
                    if isinstance(method,ast.Attribute) and method.attr=="start":
                        started.add(threads.get(ast.unparse(method.value)))
                if isinstance(stmt,ast.Return) and stmt.value and ast.unparse(stmt.value) in started:
                    result.add((name[:-3],fn.name))
    return result

def http(raw,owners,loop_only=False):
    tree=ast.parse(raw)
    names={a.asname or a.name for n in tree.body if isinstance(n,ast.ImportFrom)
           for a in n.names if (n.module,a.name) in owners}
    edits=[]
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef): continue
        methods={fn.name:fn for fn in cls.body if isinstance(fn,ast.FunctionDef)}
        if not {"setUpClass","tearDownClass"}<=methods.keys(): continue
        setup=methods["setUpClass"].body
        cleanup=methods["tearDownClass"].body
        for i,node in enumerate(setup[:-2]):
            if not (isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.value,ast.Call)
                    and ast.unparse(node.value.func) in names): continue
            obj=ast.unparse(node.targets[0])
            thread,start=setup[i+1:i+3]
            if not (isinstance(thread,ast.Assign) and len(thread.targets)==1 and isinstance(thread.value,ast.Call)
                    and ast.unparse(thread.value.func)=="threading.Thread" and not thread.value.args
                    and {k.arg:ast.unparse(k.value) for k in thread.value.keywords}=={"target":obj+".serve_forever","daemon":"True"}): continue
            var=ast.unparse(thread.targets[0])
            if ast.unparse(start)!=var+".start()" or ast.unparse(cls).count(var)!=3: continue
            for a,b in zip(cleanup,cleanup[1:]):
                if ast.unparse(a)==obj+".shutdown()" and ast.unparse(b)==var+".join()" and obj+".server_close(" not in raw:
                    edits.extend([(thread,"# Factory already started the serving thread."),(start,""),(b,obj+".server_close()")])
    if not loop_only and "urllib.request.urlopen" in raw:
        for n in ast.walk(tree):
            if isinstance(n,ast.Call) and ast.unparse(n.func)=="urllib.request.urlopen" and len(n.args) in (1,2) and not n.keywords and not any(isinstance(x,ast.Starred) for x in n.args):
                edits.append((n,ast.unparse(n)[:-1]+", timeout=5)"))
            if isinstance(n,ast.FunctionDef):
                # Preserve the content-type assertion on both success and HTTP errors.
                text=ast.unparse(n)
                if not ("with urllib.request.urlopen(req) as resp:" in text and
                        'ct = resp.getheader(\'Content-Type\') if isinstance(resp, HTTPResponse) else None' in text): continue
                for h in ast.walk(n):
                    if isinstance(h,ast.ExceptHandler) and h.name=="e" and h.type and ast.unparse(h.type)=="urllib.error.HTTPError" and [ast.unparse(x) for x in h.body]==["status = e.code","resp_body = e.read()"]:
                        edits.append((h.body[1],"with e:\n"+" "*(h.body[1].col_offset+4)+"resp_body = e.read()\n"+" "*h.body[1].col_offset+"resp = e"))
                        for stmt in n.body:
                            if isinstance(stmt,ast.Assign) and ast.unparse(stmt).startswith("ct = resp.getheader("):
                                edits.append((stmt,'ct = resp.headers.get("Content-Type")'))
    return linkage.replace(raw,edits) if edits else raw

def cache(raw):
    if "threading.local()" not in raw or "sqlite3.connect(" not in raw: return raw
    for fn in ast.parse(raw).body:
        if not isinstance(fn,ast.FunctionDef) or "_relay_path" in ast.unparse(fn): continue
        for n in fn.body:
            if not isinstance(n,ast.If) or n.orelse or len(n.body)<3: continue
            m=re.fullmatch(r"getattr\((\w+), '(\w+)', None\) is None",ast.unparse(n.test))
            first=n.body[0]
            if not m or not re.fullmatch(r"db_path = os.getenv\('[A-Z_]+', '[^']+'\)",ast.unparse(first)): continue
            obj,attr=m.groups()
            if (ast.unparse(n.body[-1])!=obj+"."+attr+" = conn" or
                not ast.unparse(n.body[1]).startswith("conn = sqlite3.connect(db_path")): continue
            pre=f"""{ast.unparse(first)}
cached = getattr({obj}, '{attr}', None)
if cached is not None:
    try:
        active = cached.in_transaction
    except sqlite3.ProgrammingError:
        {obj}.{attr} = None
    else:
        if getattr({obj}, '_relay_path', None) != db_path:
            if active:
                raise RuntimeError('Database path changed during transaction')
            cached.close()
            {obj}.{attr} = None"""
            n.body.pop(0)
            replacement=pre+"\n"+ast.unparse(n)+"\n    "+obj+"._relay_path = db_path"
            return linkage.replace(raw,[(n,replacement.replace("\n","\n"+" "*n.col_offset))])
    return raw

def fixes(files):
    owners=factories(files)
    changes={}
    for name,raw in files.items():
        if not name.endswith(".py"):continue
        if name.split("/")[-1].startswith("test"):
            new=http(raw,owners)
            trials.check_assertions(raw,new)
        else: new=mapping_edits(cache(raw),files) if "to_dict(row)" in raw else cache(raw)
        if new!=raw:
            compile(new,name,"exec")
            changes[name]=new
    return changes

def hints(files):
    notes=[]
    owners=factories(files)
    for f,raw in files.items():
        if not f.endswith(".py"): continue
        if f.startswith("test"):
            if ".serve_forever" in raw and http(raw,owners).count(".serve_forever")<raw.count(".serve_forever"):
                notes.append(f+" starts an already-running server twice")
            if "except urllib.error.HTTPError" in raw and "resp.getheader(" in raw:
                notes.append(f+" check the HTTP error branch before reading response headers")
            if "assertRaises(sqlite3.Row)" in raw: notes.append(f+" uses a row type as an exception")
            if "urlopen(" in raw and "timeout=" not in raw: notes.append(f+" HTTP requests lack explicit timeouts")
        elif cache(raw)!=raw: notes.append(f+" reuses cached connections after close or path changes")
        if "except sqlite3.IntegrityError" in raw and "Duplicate" in raw:
            notes.append(f+" distinguish uniqueness violations from other integrity failures")
        if "to_dict(row)" in raw and ("fetchall(" in raw or "fetchone(" in raw):
            notes.append(f+" check whether the serializer accepts database rows")
        if re.search(r"validate_\w+\(\{\w+: \w+\[\w+\]\}\)",raw):
            notes.append(f+" check full payload validation on single-field updates")
    return notes

def causes(report):
    buckets=Counter()
    for name,trace in report.get("errors",[]):
        frames=re.findall(r'File "([^"]+\.py)", line (\d+), in ([^\n]+)',trace)
        site=next((p.split("/")[-1]+":"+line for p,line,fn in reversed(frames) if "/unittest/" not in p),name.split(".")[0])
        buckets[site+" • "+trials.exception_line(trace)[:145]]+=1
    return buckets.most_common()

def stabilize(team):
    g=team.g
    if g.get("state")!="paused" or not g.get("jobs") or any("done" not in j or "draft" in j for j in g["jobs"].values()) or any(g.get(k) for k in ("candidate","promoting","interface_work","held_examples")):
        raise ValueError("Requires a paused swarm with all files applied and no pending edits")
    files=trials.capture(team.p)
    sources={f:files[f].decode() for f in g["jobs"] if f.endswith(".py")}
    if any(digest(raw)!=g["jobs"][f]["done"] for f,raw in sources.items()):
        raise ValueError("Project changed since generation. Inspect /swarm audit")
    changes=fixes(sources)
    if not changes: return ui.note("No supported lifecycle edits. See /swarm diagnose.")
    rounds.require(team,True)
    for hint in hints(sources): ui.note(hint)
    owners=factories(sources)
    control={f:http(raw,owners,True) for f,raw in sources.items() if f.startswith("test")}
    control={f:raw for f,raw in control.items() if raw!=sources[f]}
    used_control=False
    try:
        base=trials.run(team,files,"Lifecycle baseline",timeout=15 if control else 60)
    except trials.TrialTimeout as exc:
        ui.note(str(exc))
        if not control or not any(f in str(exc) or f[:-3]+"." in str(exc) for f in control): raise
        ui.note("Original run timed out. Measuring a temporary baseline with a single serving loop.")
        corrected={**files,**{f:raw.encode() for f,raw in control.items()}}
        base=trials.run(team,corrected,"Single-loop comparison")
        used_control=True
        if not base["errors"] and base["ok"] and not base["skipped"]:
            changes=control
            base["complete_control"]=True
    for reason,n in causes(base)[:6]: ui.note(f"{n} × {reason}")
    if not base["errors"] and not base.get("complete_control"): return ui.note("Baseline passed. No files changed.")
    g["baseline"]=dict(stamp=trials.stamp(corrected if used_control else files),results=base)
    try:
        accepted=trials.trial(team,files,base,changes,"HTTP lifecycle, SQLite isolation and model conversion",charge="local",refine=False)
        if accepted:
            g.pop("interrupted_test",None)
            g.pop("timeout_detail",None)
            if team.s.get("inflight"):
                ui.note("Inspect any interrupted command before continuing.")
            for reason,n in causes(g["last_run"])[:6]: ui.note(f"{n} × {reason}")
            ui.note("Local trial accepted. Inspect /failures before /resume.")
    finally:
        team.save("paused")

def mapping_edits(raw,files):
    """Project SELECT * rows through the imported model's public fields only."""
    from .sqlschema import describe
    tables={}
    for source in files.values(): tables.update(describe(source))
    tree=ast.parse(raw)
    models={}
    for stmt in tree.body:
        if not isinstance(stmt,ast.ImportFrom) or not stmt.module: continue
        names={a.name for a in stmt.names if not a.asname}
        source=files.get(stmt.module+".py","")
        if "to_dict" not in names or "def to_dict(obj)" not in source: continue
        for cls in ast.parse(source).body:
            if not isinstance(cls,ast.ClassDef) or cls.name not in names: continue
            if not any(ast.unparse(d) in ("dataclass","dataclasses.dataclass") for d in cls.decorator_list): continue
            fields={n.target.id:ast.unparse(n.annotation) for n in cls.body if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name)}
            table=cls.name.lower()+"s"
            if fields and fields.keys()<=tables.get(table,{}).keys(): models[table]=(cls.name,fields)
    if not models or "from datetime import date" not in raw: return raw
    edits=[]
    for fn in tree.body:
        if not isinstance(fn,ast.FunctionDef): continue
        text=ast.unparse(fn)
        sql=[n.value for n in ast.walk(fn) if isinstance(n,ast.Constant) and isinstance(n.value,str) and re.match(r"(?i)\s*SELECT\b",n.value)]
        names={m[1] for s in sql if (m:=re.search(r"(?i)\bFROM\s+(\w+)",s))}
        if len(names)!=1 or not names<=models.keys(): continue
        table=next(iter(names))
        name,fields=models[table]
        dates={k for k,v in fields.items() if v in ("date","Optional[date]") and tables[table][k].upper().startswith("TEXT")}
        def convert(k,value):
            if k not in dates: return value
            return f"(date.fromisoformat({value}) if isinstance({value}, str) else {value})"
        for call in ast.walk(fn):
            if not isinstance(call,ast.Call): continue
            if ast.unparse(call.func)==name:
                for kw in call.keywords:
                    if kw.arg in dates and isinstance(kw.value,ast.Name) and kw.value.id==kw.arg and f"{kw.arg} = row['{kw.arg}']" in text:
                        edits.append((kw.value,convert(kw.arg,kw.arg)))
                    elif kw.arg in dates and ast.unparse(kw.value)=="date.today().isoformat()":
                        edits.append((kw.value,"date.today()"))
            if not re.fullmatch(r"to_dict\(\w+\)",ast.unparse(call)) or not all(re.match(r"(?i)\s*SELECT\s+\*\s+FROM\s+",s) and not re.search(r"(?i)\bJOIN\b",s) for s in sql): continue
            row=ast.unparse(call.args[0])
            if f"{row} = cur.fetchone()" not in text and not (f"for {row} in rows" in text and "rows = cur.fetchall()" in text): continue
            indent=" "*(call.col_offset+4)
            params=(",\n"+indent).join(k+"="+convert(k,f"{row}[{k!r}]") for k in fields)
            edits.append((call,f"to_dict({name}(\n{indent}{params},\n{indent[:-4]}))"))
        for stmt in fn.body:
            if not isinstance(stmt,ast.For) or not re.fullmatch(r"for field in payload:\n    validate_\w+_payload\(\{field: payload\[field\]\}\)",ast.unparse(stmt)): continue
            if not re.search(r"row = cur.fetchone\(\)\s+if not row:\s+raise ValueError\(",text): continue
            check=next((n for n in ast.walk(fn) if isinstance(n,ast.If) and ast.unparse(n.test)=="not row" and not n.orelse),None)
            if not check or check.lineno<=stmt.end_lineno: continue
            validator=ast.unparse(stmt.body[0].value.func)
            edits.extend([(stmt,"# Validate the merged record after loading it."),(check,ast.get_source_segment(raw,check)+"\n"+" "*check.col_offset+validator+"({**dict(row), **payload})")])
    return linkage.replace(raw,edits) if edits else raw
