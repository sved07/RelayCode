"""Independent checks for run_server(host,port) applications. Local, opt-in."""
import ast
import json
import os
from pathlib import Path
import pkgutil
import re
import subprocess
import sys
import tempfile
from . import trials,ui
from .project import clean

def library():
    book=dict(title="Orbits",author="J Lee",isbn="9780441013593")
    loan=dict(book_id=1,borrower_id=1,due_date="2001-01-01")
    return {"env":"LIBRARY_DB_PATH","checks":[
        ["POST","/books",{},400],
        ["POST","/books",book,201,dict(id=1,**book)],
        ["POST","/books",book,409],
        ["GET","/books/1",None,200,dict(id=1,**book)],
        ["GET","/books/999",None,404],
        ["PUT","/books/999",{"title":"Lost"},404],
        ["POST","/borrowers",dict(name="Alex",email="alex@example.org"),201,{"id":1}],
        ["POST","/checkout",dict(loan,book_id=999),400],
        ["POST","/checkout",dict(loan,borrower_id=999),400],
        ["POST","/loans",loan,201,{"id":1}],
        ["POST","/loans",loan,409],
        ["GET","/loans/active",None,200,[dict(id=1,**loan)]],
        ["GET","/loans/overdue",None,200,[dict(id=1,**loan)]],
        ["PUT","/loans/1/return",{},200],
        ["PUT","/loans/1/return",{},400],
        ["GET","/loans/active",None,200,[]],
        ["DELETE","/books/1",None,200],
        ["GET","/books/1",None,404]]}

def validate(plan):
    if not isinstance(plan,dict) or not re.fullmatch(r"[A-Z][A-Z0-9_]*_DB_PATH",str(plan.get("env",""))):
        raise ValueError("Provide a database environment name ending in _DB_PATH")
    checks=plan.get("checks")
    if not isinstance(checks,list) or not 1<=len(checks)<=40 or len(json.dumps(plan))>24000:
        raise ValueError("Use 1 to 40 compact HTTP checks")
    for r in checks:
        if not isinstance(r,list) or len(r) not in (4,5) or r[0] not in ("GET","POST","PUT","DELETE","PATCH") or not isinstance(r[1],str) or not re.fullmatch(r"/(?!/)[a-zA-Z0-9/?=&_.%-]*",r[1]) or type(r[3])!=int or not 100<=r[3]<600:
            raise ValueError("Expected [method, path, JSON body, status, optional expected JSON]")
    return plan

PROBE=r"""
import os,sys,http.client,json
p=json.load(sys.stdin)
os.environ[p["env"]]=os.path.abspath("probe.sqlite")
sys.path.insert(0,os.getcwd())
from server import run_server
print("__HTTP_STAGE__startup",file=sys.stderr,flush=True)
srv=run_server(host="127.0.0.1",port=0)
results=[]
try:
    for row in p["checks"]:
        print("__HTTP_STAGE__request",file=sys.stderr,flush=True)
        method,path,body,status=row[:4]
        conn=http.client.HTTPConnection("127.0.0.1",srv.server_address[1],timeout=2)
        try:
            conn.request(method,path,None if body is None else json.dumps(body),{"Content-Type":"application/json"})
            res=conn.getresponse()
            content=res.read(1048577)
            issue=""
            if res.status!=status: issue=f"expected {status}, got {res.status}"
            elif res.headers.get_content_type()!="application/json": issue="expected application/json"
            else:
                value=json.loads(content)
                if len(row)==5: issue=compare(value,row[4],subset=True)
            results.append(issue)
        except (ValueError,OSError,http.client.HTTPException) as exc:
            results.append(type(exc).__name__)
        finally: conn.close()
finally:
    print("__HTTP_STAGE__shutdown",file=sys.stderr,flush=True)
    srv.shutdown()
    srv.server_close()
print("\n__HTTP37__"+json.dumps(results))
"""

def check(team,files,plan,label):
    validate(plan)
    if "server.py" not in files: raise ValueError("Expected server.py with a running run_server(host,port) factory")
    if not team.a.approve("Run UNSANDBOXED local HTTP checks in a temporary copy • "+label+"?",shell=True):
        raise ValueError("HTTP checks declined")
    with tempfile.TemporaryDirectory() as td:
        for name,data in files.items():
            if not name.endswith(".py"):continue
            f=Path(td)/name
            if not f.resolve().is_relative_to(Path(td).resolve()): raise ValueError("Invalid module path")
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(data)
        env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","SYSTEMROOT")}
        script=pkgutil.get_data("relaycode","assertions.py").decode()+"\n"+PROBE
        try:
            proc=subprocess.run([sys.executable,"-I","-B","-c",script],cwd=td,env=env,input=json.dumps(plan),capture_output=True,text=True,timeout=25)
        except subprocess.TimeoutExpired as exc:
            output=exc.stderr or b""
            if isinstance(output,bytes):
                output=output.decode(errors="replace")
            stage="import"
            for line in output.splitlines():
                if line in ("__HTTP_STAGE__startup","__HTTP_STAGE__request","__HTTP_STAGE__shutdown"):
                    stage=line.removeprefix("__HTTP_STAGE__")
            raise ValueError(f"HTTP checks timed out after 25 seconds during {stage}") from None
        if proc.returncode or "\n__HTTP37__" not in proc.stdout:
            raise ValueError("HTTP probe failed • "+clean(proc.stderr[-300:]))
        results=json.loads(proc.stdout.rsplit("\n__HTTP37__",1)[1])
        if len(results)!=len(plan["checks"]) or not all(isinstance(x,str) for x in results):
            raise ValueError("Incomplete HTTP evidence")
    ui.note(f"{label} • {results.count('')}/{len(results)} independent HTTP checks passed")
    return [clean(msg)[:150] for msg in results]

def describe(plan,results):
    return [f"{i+1} {r[0]} {r[1]} • {msg}" for i,(r,msg) in enumerate(zip(plan["checks"],results)) if msg]

def command(team,arg):
    g=team.g
    if not g.get("jobs"):raise ValueError("Open an existing swarm first")
    files=trials.capture(team.p)
    if arg=="http library": plan=library()
    elif arg=="http file": plan=validate(json.loads(files["relay_http.json"]))
    elif arg=="http" and g.get("http37"):plan=g["http37"]["plan"]
    else: raise ValueError("Use /swarm http library or /swarm http file")
    results=check(team,files,plan,"Baseline")
    g["http37"]=dict(plan=plan,results=results,stamp=trials.stamp(files))
    team.p.save()
    for msg in describe(plan,results): ui.note(msg)

def regression(team,files,candidate):
    saved=team.g.get("http37")
    if not saved:return ""
    plan=saved["plan"]
    if saved["stamp"]!=trials.stamp(files):
        raise ValueError("HTTP baseline changed. Run /swarm http before continuing.")
    results=check(team,candidate,plan,"Repair")
    team.trial_http38=[i for i,error in enumerate(results) if not error]
    lost=[i for i,(a,b) in enumerate(zip(saved["results"],results)) if not a and b]
    if lost:return "Lost HTTP check "+str(lost[0]+1)+" • "+results[lost[0]]
    return ""

def rank(files,log):
    if not re.search(r"(?i)test_\w*(http|endpoint|route)|HTTPError|HTTPStatus",log):return []
    classes=[]
    for f,raw in files.items():
        if not f.endswith(".py") or Path(f).stem.startswith("test"):continue
        if re.search(r"def (handle_request|dispatch|route)\(",raw):priority=0
        elif "BaseHTTPRequestHandler" in raw:priority=1
        elif Path(f).stem in ("service","handlers"):priority=2
        else:continue
        classes.append((priority,f))
    return [f for _,f in sorted(classes)]

def exception_risk(before,after):
    def inventory(raw):
        result={}
        for fn in ast.parse(raw).body:
            if not isinstance(fn,ast.FunctionDef):continue
            for n in ast.walk(fn):
                if isinstance(n,ast.Raise) and isinstance(n.exc,ast.Call) and n.exc.args and isinstance(n.exc.args[0],ast.Constant):
                    msg=n.exc.args[0].value
                    if isinstance(msg,str) and re.search(r"not found|does not exist|missing (?:book|borrower|record|resource)",msg,re.I):
                        result[fn.name,msg]=ast.unparse(n.exc.func)
        return result
    old=inventory(before)
    for key,kind in inventory(after).items():
        if key in old and old[key]!=kind and kind.split(".")[-1]=="IntegrityError":
            return f"{key[0]} changes missing-resource errors into database conflicts"
    return ""

def standalone(root,profile):
    from types import SimpleNamespace
    from .__main__ import confirm
    sources={p.name:p.read_bytes() for p in root.glob("*.py") if p.is_file() and not p.is_symlink()}
    plan=library() if profile=="library" else validate(json.loads((root/"relay_http.json").read_text()))
    team=SimpleNamespace(a=SimpleNamespace(approve=lambda q,shell:confirm(q)))
    results=check(team,sources,plan,"Local HTTP verification")
    for item in describe(plan,results):ui.note(item)
    if any(results):raise SystemExit(1)
