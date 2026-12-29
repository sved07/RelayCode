"""Shared behavior, staged Python checks, and offline evidence for existing projects."""
import ast
import pkgutil
from . import assertions
import json
import re
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from . import contracts, trials, ui, scheduler, upstream
from .quality import test_file
from .project import clean,digest

GUIDE="""
Also include "rules" (a JSON object mapping short decision names to concrete behavior)
and "examples" (a list of JSON objects like {"file":"validation.py","function":"check","args":[0],"raises":"ValueError"}
or {"file":"calc.py","function":"add","args":[1,2],"expect":3}).
Resolve ambiguities ONCE, including edge inputs, sign conventions, exact CSV header order,
CLI syntax, database location and isolation when applicable. Record assumptions as rules.
For HTTP examples use handle_request(method, path, ...) with an uppercase HTTP method and simple route.
Avoid filesystem paths. Use local database filenames ending in .sqlite. Use JSON arrays for tuple results.
Use public top-level functions with JSON-compatible arguments. For stateful examples add setup as a list of {"function":"create_record","args":[...]} calls in that module before the check. Use optional "save":"item" on a setup call and "@ref/item.id" or "@ref/item" in subsequent arguments for returned fields or scalar IDs. Use exact expect by default. Only for explicitly specified flexible requirements use match=contains with a nonempty object, schema with required field types, predicate with {"op":"ge","value":0}, or reference with "@ref/item.id". Never relax an exact contract. Do not assume records exist. Examples run in order within each module. Use an explicit environment variable ending in _DB_PATH for database isolation and document it in rules.
Plan dependencies in import order. Do not invent contract.json, contract.py or test_contract.py to document a plan.
Keep assignments focused. Divide required test cases across jobs. Give each test job the implementation files it exercises.
"""
WORKER="""
The user's request is authoritative. Follow the same rules and acceptance examples as the other workers.
For flat projects use absolute sibling imports. Check actual constructor fields and return annotations before calling APIs. Never invent a missing database helper. Implement missing required behavior in your assigned layer. Import assigned APIs directly. Don't assume extra CLI flags, repr formats, exact wording, types or validation
behavior beyond the request and contract. CLI tests must use real documented commands with temporary storage.
Honor planned_contracts exactly. Use insert_defaults for missing fields if provided. Use sqlite_schema evidence: include all required columns without defaults in INSERT statements. Distinguish unique constraint errors from NOT NULL and foreign key errors. Do not duplicate a different worker's tests or add a separate contract implementation."""

def rules(plan,graph):
    data=plan.get("rules",{})
    examples=plan.get("examples",[])
    if not isinstance(data,dict) or not isinstance(examples,list) or len(examples)>16 or len(data)>24:
        raise ValueError("Expected up to 24 rules and 16 acceptance examples")
    saved={}
    for k,v in data.items():
        if not isinstance(v,str) or not v.strip() or len(v)>600 or not k.strip() or len(k)>80:
            raise ValueError("Use short named behavior rules with string values")
        key=k.lower().strip().replace(" ","_")
        if key in saved:
            raise ValueError("Duplicate behavioral decision • "+key)
        saved[key]=clean(v)
    known={}
    for row in examples:
        if not isinstance(row,dict):
            raise ValueError("Example must be an object")
        f=row.get("file")
        fn=row.get("function","")
        if (f not in graph or not re.fullmatch(r"[a-zA-Z_]\w*\.py",f) or test_file(f)
                or not isinstance(fn,str) or not fn.isidentifier() or fn.startswith("_")
                or not isinstance(row.get("args"),list) or sum(k in row for k in ("expect","raises","expect_type"))!=1 or ("expect_type" in row and not str(row["expect_type"]).isidentifier())
                or ("raises" in row and not re.fullmatch(r"[A-Za-z_]\w*Error",str(row["raises"])))):
            raise ValueError("Invalid function example • "+str(f))
        from . import fixtures
        fixtures.validate(row)
        fixtures.ordered(row)
        assertions.validate(row)
        key=json.dumps([f,fn,row["args"],row.get("setup",[])],sort_keys=True)
        result=json.dumps([row.get("raises"),row.get("expect"),row.get("expect_type"),row.get("match","exact"),row.get("extra_fields")],sort_keys=True)
        if key in known and known[key]!=result:
            raise ValueError("Conflicting outcomes for "+fn)
        known[key]=result
    if len(json.dumps([saved,examples]))>4500:
        raise ValueError("Shorten behavior rules and examples")
    return saved,examples

def extract(name,text):
    if not isinstance(text,str):
        raise ValueError("Empty draft")
    raw=text.strip()
    if name.endswith(".py"):
        try:
            ast.parse(text)
            return text
        except SyntaxError:
            blocks=re.findall(r"(?ims)^[ \t]*```(?:python3?|py)?[ \t]*\n(.*?)^[ \t]*```[ \t]*$",raw)
            if len(blocks)==1:
                ast.parse(blocks[0])
                return blocks[0]
    elif name.lower().endswith(".md"):
        for _ in range(2):
            outer=re.fullmatch(r"(?is)```(?:markdown|md)\s*\n(.*)\n```",raw)
            if not outer:
                break
            raw=outer[1].strip()
        return raw+"\n"
    return text

def test_issues(raw,task,contract,examples):
    tree=ast.parse(raw)
    issues=[]
    allowed=(task+" "+contract).lower()
    for n in ast.walk(tree):
        if not isinstance(n,ast.Call):
            continue
        method=ast.unparse(n.func).split(".")[-1]
        if method.startswith("assert") and "repr" not in allowed and "representation" not in allowed:
            if any(isinstance(a,ast.Call) and ast.unparse(a.func)=="repr" for a in n.args) and any(isinstance(a,ast.Constant) and isinstance(a.value,str) for a in n.args):
                issues.append(f"line {n.lineno} • exact repr is unspecified. Check public fields instead")
        if method in ("assertEqual","assertRaises") and len(n.args)>=2:
            for case in examples:
                if "expect_type" in case or case.get("match")=="reference": continue
                fn=case["function"]
                try:
                    if method=="assertRaises":
                        if ast.unparse(n.args[1]).split(".")[-1]!=fn: continue
                        args=[ast.literal_eval(a) for a in n.args[2:]]
                        conflict=case.get("raises")!=ast.unparse(n.args[0])
                    else:
                        call=n.args[0]
                        if not isinstance(call,ast.Call) or ast.unparse(call.func).split(".")[-1]!=fn or call.keywords: continue
                        args=[ast.literal_eval(a) for a in call.args]
                        conflict=bool(assertions.mismatch(case,ast.literal_eval(n.args[1])))
                    if conflict and args==case["args"]:
                        issues.append(f"line {n.lineno} • expectation conflicts with example for {fn}")
                except (ValueError,TypeError):
                    continue
    return issues

def current(team):
    return {f:team.p.path(f).read_text() for f,j in team.g["jobs"].items()
            if f.endswith(".py") and "done" in j and team.p.path(f).is_file()}

def findings(team):
    sources=current(team)
    g=team.g
    staged={f:j["draft"] for f,j in g["jobs"].items() if f.endswith(".py") and "draft" in j and "done" not in j}
    if staged:
        ui.note("Including saved drafts   "+", ".join(staged))
        sources.update(staged)
        work=g.get("interface_work",{})
        if work.get("changes"):
            from .reconcile import snapshot_id
            scope={k:sources[k] for k in work.get("scope",[]) if k in sources}
            if scope and work.get("id")==snapshot_id(trials.stamp(trials.capture(team.p)),scope,g):
                sources.update(work["changes"])
                ui.note("Showing current trial edits   "+", ".join(work["changes"]))
            else: ui.note("Unverified trial snapshot excluded")
    from . import linkage
    from . import architecture
    notes=sorted(contracts.violations(sources)|linkage.inspect_files(sources)[0]|architecture.gaps(g["jobs"],sources))
    notes+=architecture.inventory(team,sources)
    from . import sqlschema
    schemas={}
    for raw in sources.values():
        try: schemas.update(sqlschema.describe(raw))
        except SyntaxError: pass
    for f,raw in sources.items():
        try: notes.extend(f+" • "+n for n in sqlschema.missing_columns(raw,schemas))
        except SyntaxError: pass
    from .testfix import warnings
    notes+=warnings(sources,g["task"],g.get("rules",{}))
    for f,raw in sources.items():
        if not test_file(f): continue
        for issue in test_issues(raw,g["task"],g.get("contract","")+" "+str(g.get("rules",{})),g.get("examples",[])):
            notes.append(f+" • "+issue)
    run=g.get("baseline",{}).get("results") or g.get("last_run")
    if run:
        from . import diagnostics
        failure="\n".join(i+" "+t for i,t in run["errors"])
        notes+=diagnostics.conflicts(sources,failure)
        for label,items in trials.group(run):
            notes.append(f"{label} ({len(items)}) • {items[0][0]} • "+trials.exception_line(items[0][1])[:155])
    return notes

def show(team):
    if not team.g:
        ui.note("Start a swarm to audit its files.")
        return
    ui.title("Contract audit","local only")
    ui.note(team.g.get("contract","No saved contract")[:800])
    for k,v in team.g.get("rules",{}).items(): ui.note(k+"   "+v)
    if not team.g.get("rules"):
        ui.note("No structured rules saved. Existing tests and code remain unchanged.")
    from . import testintent
    notes=testintent.warnings(current(team))+findings(team)
    from .diagnostics import readme_issues
    for f in team.g.get("jobs",{}):
        if Path(f).name.lower()=="readme.md" and team.p.path(f).is_file():
            notes[:0]=readme_issues(current(team),team.p.path(f).read_text(errors="replace")[:30000])
    for n in notes[:18]: ui.note("• "+n)
    if not notes: ui.note("No obvious conflicts in the available evidence.")
    ui.note("Static checks are advisory. Use /failures for the saved test errors.")

from . import fixtures
PROBE=pkgutil.get_data("relaycode","assertions.py").decode()+"\n"+fixtures.RUNTIME+r"""
import sys,importlib,json,os,dataclasses,tempfile,inspect
sys.path.insert(0,os.getcwd())
data=json.loads(sys.stdin.read())
with tempfile.TemporaryDirectory(dir=os.getcwd()) as storage:
    for key in data.get("db_env",[]):
        os.environ[key]=os.path.abspath(os.path.join(storage,key+".sqlite"))
    dbs={}
    for f in data["modules"]:
        mod=importlib.import_module(f[:-3])
        if f in data["initialize"]:
            mod.init_db(os.path.join(storage,"schema-"+f+".sqlite"))
        for c in data["examples"]:
            if c["file"]!=f: continue
            fn=getattr(mod,c["function"])
            saved={}
            def resolve(arg):
                if isinstance(arg,str) and arg.startswith("@ref/"):
                    name,_,field=arg[5:].partition(".")
                    value=saved[name]
                    if dataclasses.is_dataclass(value): value=dataclasses.asdict(value)
                    if field:
                        if not isinstance(value,dict) or field not in value: fixture_error("Missing result field "+field)
                        value=value[field]
                    if type(value) is not int and not (isinstance(value,str) and value.isalnum()):
                        fixture_error("Expected an integer or alphanumeric ID")
                    return value
                if isinstance(arg,list): return [resolve(v) for v in arg]
                if isinstance(arg,dict): return {k:resolve(v) for k,v in arg.items()}
                if isinstance(arg,str) and arg.startswith("@db/"):
                    if arg not in dbs:
                        path=os.path.join(storage,str(len(dbs))+".sqlite")
                        dbs[arg]=path
                        if c["function"]!="init_db" and os.path.isfile("db.py"):
                            init=getattr(importlib.import_module("db"),"init_db",None)
                            if callable(init): init(path)
                    return dbs[arg]
                return arg
            for step in c.get("setup",[]):
                try:
                    setup_fn=getattr(mod,step["function"])
                    values=resolve(step["args"])
                    inspect.signature(setup_fn).bind(*values)
                    result=setup_fn(*values)
                    if "save" in step: saved[step["save"]]=result
                except Exception as e:
                    fixture_error(step["function"]+" setup failed: "+str(e))
            args=resolve(c["args"])
            signature=inspect.signature(fn)
            signature.bind(*args)
            if "_route" in c:
                position,field=c["_route"]
                params=list(signature.parameters.values())
                allowed=data["fields"] if field is None else ["request","req","http_request"]
                if position>=len(params) or params[position].name.lower() not in allowed:
                    raise ValueError("HTTP route does not match handler signature")
                if field is None and params[position-1].name.lower() not in ("method","verb","http_method","request_method"):
                    raise ValueError("HTTP method does not match handler signature")
            if c.get("_borrower"): supply_borrower(storage,fn,args)
            try: value=fn(*args)
            except Exception as e:
                if type(e).__name__!=c.get("raises"): raise
            else:
                if "expect_type" in c:
                    if type(value).__name__!=c["expect_type"]:
                        raise AssertionError("Unexpected result type for "+c["function"])
                    continue
                if "_route" in c and isinstance(value,tuple) and isinstance(c.get("expect"),list):
                    value=list(value)
                if dataclasses.is_dataclass(value): value=dataclasses.asdict(value)
                reason=mismatch(c,value,resolve)
                if reason:
                    raise AssertionError("Outcome disagrees with example for "+c["function"]+" • "+reason)
print("__RELAY_CHECKED__")
"""

def probe(team,files,modules,examples):
    from . import fixtures
    env_keys=fixtures.db_env(team.g.get("rules",{}))
    examples=scheduler.examples(examples,team.g["jobs"])
    from . import endpoints
    examples=[{k:v for k,v in c.items() if k not in ("_route","_borrower")} for c in examples]
    fixtures.prepare(examples,env_keys)
    for c in examples:
        assertions.validate(c)
        if c.get("setup"): c["setup"]=fixtures.ordered(c)
        if c.get("_borrower") and c["file"] in modules:
            ui.note("Checkout fixture • supply missing borrower in temporary SQLite only")
        route=endpoints.slot(c)
        if route is not None: c["_route"]=route
    initialize=[f for f in modules if f in files and upstream.sqlite_init(files[f].decode())]
    extra=" and SQLite initialization" if initialize else ""
    if not team.a.approve("Run UNSANDBOXED imports"+extra+" and acceptance examples in a temporary copy • "+", ".join(modules)+"?",shell=True):
        raise ValueError("Integration check declined. Drafts saved.")
    with tempfile.TemporaryDirectory() as tmp:
        for name,raw in files.items():
            p=Path(tmp)/name
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(raw)
        groups=[modules]
        if env_keys and len(modules)>1:
            groups=[[f] for f in modules]
        for group in groups:
            try:
                result=subprocess.run(
                    [sys.executable,"-I","-B","-c",PROBE],
                    input=json.dumps(dict(modules=group,db_env=env_keys,examples=examples,
                                          initialize=initialize,fields=sorted(endpoints.FIELDS))).encode(),
                    cwd=tmp,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=25,
                    env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","TMPDIR","VIRTUAL_ENV")})
            except subprocess.TimeoutExpired:
                raise ValueError("Integration probe timed out after 25 seconds during imports or acceptance checks") from None
            if result.returncode or not result.stdout.rstrip().endswith(b"__RELAY_CHECKED__"):
                if b"ValueError: FIXTURE_BLOCKED " in result.stdout:
                    detail=result.stdout.rsplit(b"ValueError: FIXTURE_BLOCKED ",1)[1].decode(errors="replace")
                    raise ValueError("Fixture blocked • "+clean(detail)[:250]+" • /swarm examples")
                return clean(result.stdout[-1500:].decode(errors="replace").replace(tmp,".")) or "Import did not finish"
    return ""

def gate(team,staged=None):
    g=team.g
    jobs=g["jobs"]
    drafts={f:j["draft"] for f,j in jobs.items() if f.endswith(".py") and "draft" in j and "done" not in j and (staged is None or f in staged)}
    if not drafts: return []
    for name in drafts:
        p=team.p.path(name)
        now=digest(p.read_bytes().decode()) if p.exists() else None
        if now!=jobs[name].get("base") and now!=digest(drafts[name]):
            jobs[name].pop("draft",None)
            team.save("paused")
            raise ValueError("Changed during generation • "+name)
    sources=current(team)
    issues=contracts.violations({**sources,**drafts})-contracts.violations(sources)
    bad={}
    for issue in sorted(issues):
        owner=issue.split()[0]
        if owner in drafts: bad[owner]=issue
    for f,raw in drafts.items():
        if test_file(f):
            flaws=test_issues(raw,g["task"],g.get("contract","")+" "+str(g.get("rules",{})),g.get("examples",[]))
            if team.s.get("case41"):
                from . import childcheck
                flaws+=childcheck.unexpected_cli(raw,{**sources,**drafts},team.s["contract41"])
            if flaws: bad[f]=flaws[0]
    modules=[f for f in drafts if not test_file(f) and re.fullmatch(r"[a-zA-Z_]\w*\.py",f) and f not in ("setup.py","__main__.py")]
    modules=scheduler.order(jobs,modules)
    from . import reconcile
    if modules and not any(test_file(f) for f in bad) and reconcile.check(team,sources,drafts,modules):
        return []
    if modules and not bad:
        files=trials.capture(team.p)
        files.update({f:raw.encode() for f,raw in drafts.items()})
        stamp=trials.stamp(files)
        if g.get("checked_stamp")!=stamp:
            issue=probe(team,files,modules,g.get("examples",[]))
            if issue:
                owner=upstream.owner(issue,jobs)
                from . import coord33
                if (owner and ("TypeError:" in issue or "AttributeError:" in issue)
                        and (owner in sources or jobs[owner].get("rejected",0))
                        and reconcile.check(team,sources,drafts,modules,issue)):
                    return []
                if owner in drafts:
                    from . import sqlschema
                    corrected=upstream.quote_table(drafts[owner],issue) or sqlschema.repair_import(drafts[owner],issue)
                    if corrected:
                        ui.note("Rechecking SQLite repair locally   "+owner)
                        jobs[owner]["draft"]=corrected
                        team.save("running")
                        return gate(team,staged)
                    if coord33.schema(sources) and reconcile.check(team,sources,drafts,modules,issue):
                        return []
                elif owner and "done" in jobs[owner] and not test_file(owner) and ("sqlite3.OperationalError" in issue or "NameError:" in issue or "SyntaxError:" in issue):
                    upstream.fix(team,owner,issue,files,modules,modules)
                    return []
                else:
                    owner=upstream.owner(issue,modules)
                if "partially initialized module" in issue or "circular import" in issue:
                    issue="Break the import cycle. Move imports into functions when appropriate. "+issue[-260:]
                if not owner and len(modules)>1:
                    for f in modules:
                        err=probe(team,files,[f],g.get("examples",[]))
                        if err: bad[f]=err
                if not bad: bad[owner or modules[0]]=issue
            else:
                g["checked_stamp"]=stamp
                g["checked"]=list(dict.fromkeys(g.get("checked",[])+modules))
                ui.note("Integration passed   "+", ".join(modules))
    for f,msg in bad.items():
        j=jobs[f]
        j.pop("draft",None)
        j["feedback"]=clean(msg)[-400:]
        j["rejected"]=j.get("rejected",0)+1
        scheduler.repeat(j,msg)
        if j.get("route"):
            penalties=team.s.setdefault("worker_penalties",{})
            penalties[j["route"]]=min(5,penalties.get(j["route"],0)+2)
        ui.note("Revise "+f+"   "+j["feedback"])
    team.save("running")
    return list(bad)
