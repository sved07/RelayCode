"""Compare unittest outcomes in disposable copies. Execution is not sandboxed."""
from . import rounds
import ast
import difflib
from contextlib import nullcontext
from .verification import snapshot
import collections
import json
import re
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from .project import clean,digest,atomic

RUNNER=r"""
import sys,os,unittest,json,io,faulthandler
faulthandler.dump_traceback_later(float(os.environ.pop("RELAY_STACK_DELAY","45")))
sys.path.insert(0,os.getcwd())
observed=set()
target=os.environ.pop("RELAY_OBSERVE_MODULE","")
if target:
    import threading
    filename=os.path.abspath(target)
    current=None
    def observe(frame,event,arg):
        if event=="call" and current is not None and frame.f_code.co_name!="<module>" and frame.f_code.co_filename==filename:
            observed.add(current)
    sys.setprofile(observe)
    threading.setprofile(observe)
class Results(unittest.TextTestResult):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.ok=[]
    def startTest(self,t):
        print("__RELAY_PHASE__running "+t.id(),flush=True)
        global current
        super().startTest(t)
        if target:current=t.id()
    def stopTest(self,t):
        global current
        current=None
        super().stopTest(t)
        print("__RELAY_PHASE__after "+t.id(),flush=True)
    def addSuccess(self,t):
        self.ok.append(t.id())
        super().addSuccess(t)
suite=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]) if len(sys.argv)>1 else unittest.defaultTestLoader.discover(".")
r=unittest.TextTestRunner(stream=io.StringIO(),resultclass=Results).run(suite)
errors=[(t.id(),s[-1800:]) for t,s in r.errors+r.failures]
errors.extend((t.id(),"Unexpected success") for t in r.unexpectedSuccesses)
print("\n__RELAY_RESULTS__"+json.dumps(dict(observed=sorted(observed),ok=r.ok,errors=errors,count=r.testsRun,
    failures=len(r.failures),runtime_errors=len(r.errors),unexpected=len(r.unexpectedSuccesses),
    expected=len(r.expectedFailures),skips=len(r.skipped),
    skipped=[t.id() for t,s in r.skipped+r.expectedFailures])))
"""

def capture(p):
    names=set(p.listing())|set(p.state.get("written",[]))
    if len(names)>=120:
        raise ValueError("Trial copy limit reached. Use a smaller project.")
    return {n:p.path(n).read_bytes() for n in sorted(names) if p.path(n).is_file()}

def stamp(files):
    return digest(json.dumps({k:digest(v.hex()) for k,v in files.items()},sort_keys=True))

class TrialTimeout(ValueError):
    pass

def timeout_hint(output):
    lines=(output or b"").decode(errors="replace").splitlines()
    phases=[x.split("__RELAY_PHASE__",1)[1] for x in lines if "__RELAY_PHASE__" in x]
    phase=phases[-1] if phases else "during import or setup"
    frames=[]
    for line in lines:
        match=re.search(r'File "([^"]+\.py)", line (\d+), in (.+)',line)
        if match and Path(match[1]).name.startswith("test"):
            frames.append(Path(match[1]).name+":"+match[2]+" "+match[3])
    return clean("Test deadline reached • "+phase[:130]+" • "+", ".join(frames[-3:]))[:350]

def run(team,files,label,live=False,targets=(),approved=False,timeout=60,observe_module=None):
    where="project directory" if live else "temporary copy"
    if live and "tasks.json" in files and b"DATA_FILE.unlink(" in files.get("test_task_manager.py",b""):
        raise ValueError("Test code deletes tasks.json. Isolate test storage first.")
    if not approved and not team.a.approve("Run UNSANDBOXED unittest discovery in "+where+" • "+label+" and share failure excerpts?",shell=True):
        raise ValueError("Trial declined. Original files unchanged.")
    with (nullcontext(team.p.root) if live else tempfile.TemporaryDirectory()) as td:
        root=Path(td)
        for name,content in ([] if live else files.items()):
            f=root/name
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(content)
        env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","TMPDIR","VIRTUAL_ENV")}
        if observe_module:env["RELAY_OBSERVE_MODULE"]=observe_module
        flags=["-B"] if live else ["-I","-B"]
        env["RELAY_STACK_DELAY"]=str(max(0.05,timeout*0.7))
        try:
            proc=subprocess.run([sys.executable,*flags,"-c",RUNNER,*targets],cwd=root,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            detail=timeout_hint(exc.stdout)
            if hasattr(team,"g"): team.g["timeout_detail"]=detail
            raise TrialTimeout(detail) from exc
        out=proc.stdout.decode(errors="replace")
        if proc.returncode or "\n__RELAY_RESULTS__" not in out:
            raise ValueError("Trial failed to report results • "+clean(out[-150:]))
        report=json.loads(out.rsplit("\n__RELAY_RESULTS__",1)[1].splitlines()[0])
        for name,content in files.items():
            if name.endswith(".py") and ((root/name).is_symlink() or (root/name).read_bytes()!=content):
                raise ValueError("Tests modified Python source in trial • "+name)
        report["errors"]=[[clean(i),clean(s.replace(str(root),"."))] for i,s in report["errors"]]
        report["ok"]=[clean(i) for i in report["ok"]]
        report["skipped"]=[clean(i) for i in report["skipped"]]
        print(label,"•",report["count"],"run •",len(report["errors"]),"failures/errors •",len(report["skipped"]),"skipped/expected failures")
        return report

def exception_line(trace):
    lines=trace.strip().splitlines()
    for line in reversed(lines):
        if re.match(r"^(?:[\w.]+\.)?[A-Za-z_]\w*(?:Error|Exception|Warning|Interrupt|Exit)(?::|$)",line):
            return line
    return next((line for line in reversed(lines) if re.match(r"^[A-Za-z_]\w*:",line)),"Unclassified")

def group(report):
    groups={}
    for name,trace in report["errors"]:
        cause=exception_line(trace).split(":")[0][:90]
        module=name.split(" (",1)[1].rstrip(")") if name.startswith(("setUpClass (","tearDownClass (","setUpModule (","tearDownModule (")) else name
        key=module.split(".")[0]+" • "+cause
        groups.setdefault(key,[]).append((name,trace))
    return sorted(groups.items(),key=lambda pair:-len(pair[1]))

def summary(report):
    return {k:len(v) for k,v in group(report)}

def compare(old,new,allow_equal=False):
    Counter=collections.Counter
    lost=Counter(old["ok"])-Counter(new["ok"])
    if lost:
        return "Previously passing test lost • "+next(iter(lost))
    if new["count"]<old["count"]:
        return "Fewer tests executed"
    if Counter(new["skipped"])-Counter(old["skipped"]):
        return "New skipped or expected failure"
    before=Counter(i for i,t in old["errors"])
    after=Counter(i for i,t in new["errors"])
    if after-before:
        return "New failure • "+next(iter(after-before))
    if old.get("complete_control") and not before and not after and old["ok"] and not new["skipped"] and Counter(old["ok"])==Counter(new["ok"]) and old["count"]==new["count"]:
        return ""
    if (allow_equal and old["count"]==new["count"] and before==after
            and Counter(old["ok"])==Counter(new["ok"]) and Counter(old["skipped"])==Counter(new["skipped"])):
        return ""
    if not before-after:
        return "No failing test fixed"
    missing=before-after-Counter(new["ok"])
    if any(not i.startswith(("setUpClass (","tearDownClass (","setUpModule (","tearDownModule (","unittest.loader._FailedTest.")) and " (" not in i for i in missing):
        return "Failing test disappeared without passing"
    if missing and not (Counter(new["ok"])-Counter(old["ok"])):
        return "Fixture error disappeared without additional passing tests"
    return ""

def check_assertions(old,new):
    def assertions(text):
        return collections.Counter(ast.dump(n) for n in ast.walk(ast.parse(text)) if isinstance(n,ast.Assert)
            or isinstance(n,ast.Call) and ast.unparse(n.func).split(".")[-1].startswith(("assert","fail")))
    if assertions(old)!=assertions(new):
        raise ValueError("Test assertion changes forbidden")

def record(team,decision,reason):
    g=team.g
    g["decisions"]=(g.get("decisions",[])+[decision+" • "+clean(reason)[:230]])[-12:]
    print(g["decisions"][-1])
    team.save("running",g["decisions"][-1])

def restore(team):
    """Recover an interrupted multi-file promotion without overwriting external edits."""
    g=team.g
    tx=g.get("promoting")
    if not tx:
        return
    for f,old in tx["before"].items():
        now=team.p.path(f).read_bytes().decode()
        if now not in (old,tx["after"][f]):
            raise ValueError("External edit during promotion • "+f)
    for f,old in tx["before"].items():
        path=team.p.path(f)
        if path.read_bytes()!=old.encode():
            atomic(path,old)
        g["jobs"][f].update(done=digest(old),base=digest(old),draft=tx["after"][f])
    team.s["undo"]=tx["undo"]
    team.s["step"]=tx["step"]
    team.s.pop("tested",None)
    g.pop("promoting")
    team.save("paused","Interrupted promotion rolled back")

def promote(team):
    g=team.g
    proposal=g["candidate"]
    changes=proposal["changes"]
    if stamp(capture(team.p))!=proposal["stamp"]:
        raise ValueError("Project changed since trial. Use /swarm discard to drop this proposal.")
    g["promoting"]=dict(before={f:team.p.path(f).read_bytes().decode() for f in changes},
        after=changes,undo=list(team.s.get("undo",[])),step=team.s.get("step",0))
    team.save("running")
    try:
        for f in changes:
            team.p.previewed=team.a.policy=="shell" and getattr(team,"preview_stamp",None)==proposal["stamp"]
            try:
                team.apply(f,g["jobs"][f])
            finally:
                team.p.previewed=False
        live=capture(team.p)
        actual=run(team,live,"Project verification",live=True)
        if proposal.get("recovery"):
            from . import recovery29
            problem=recovery29.compare(g["baseline"]["results"],actual)
            if not problem and not recovery29.checks(team,live):
                problem="Live acceptance checks failed"
        else:
            problem=compare(g["baseline"]["results"],actual,bool(proposal.get("acceptance_first") and proposal.get("acceptance42")))
            if collections.Counter(proposal.get("paired_passes",[]))-collections.Counter(actual["ok"]):problem="Lost paired test gains"
        if not problem and proposal.get("acceptance42"):
            from . import childcheck
            final=childcheck.evidence(team,live,"post-edit")
            if not childcheck.compare(proposal["acceptance42"],final):
                problem="Independent benchmark check lost"
        if not problem and g.get("http37"):
            from . import httpcheck
            saved=g["http37"]
            outcomes=httpcheck.check(team,live,saved["plan"],"Post-edit")
            if any(not a and b for a,b in zip(saved["results"],outcomes)) or any(outcomes[i] for i in proposal.get("paired_http",[])):
                problem="Independent HTTP regression"
            else:saved.update(stamp=stamp(live),results=outcomes)
        if problem:
            restore(team)
            for f in changes:
                g["jobs"][f].pop("draft",None)
            g.pop("candidate")
            g["rejected_patches"]=(g.get("rejected_patches",[])+[stamp(live)])[-16:]
            g["last_diagnosis"]="Live regression: "+problem
            record(team,"Rolled back",problem)
            return False
    except TrialTimeout as exc:
        restore(team)
        for f in changes:g["jobs"][f].pop("draft",None)
        g.pop("candidate",None)
        before=capture(team.p)
        before.update({f:raw.encode() for f,raw in changes.items()})
        g["rejected_patches"]=(g.get("rejected_patches",[])+[stamp(before)])[-16:]
        g["last_diagnosis"]="Live verification timed out • "+str(exc)
        record(team,"Rolled back",g["last_diagnosis"])
        return False
    except BaseException:
        restore(team)
        if proposal.get("recovery") or proposal.get("acceptance42"):
            for f in changes: g["jobs"][f].pop("draft",None)
            g.pop("candidate",None)
            team.save("paused")
        raise
    g.pop("promoting")
    g.pop("candidate")
    g.pop("baseline",None)
    team.s.pop("tested",None)
    passed=actual["count"]-len(actual["skipped"])
    problems=actual["errors"]
    log=("Exit "+("1" if problems else "0")+" • python -m unittest (structured)\n"
        +"\n".join(i+" "+t[-250:] for i,t in problems)[:3000]
        +f"\nRan {actual['count']} tests in project\n"
        +(f"FAILED (errors={len(problems)})" if problems else "OK"))
    team.a.remember({"action":"run","argv":["python3","-m","unittest"],"result":log})
    g["failure"]=log if problems else ""
    g["clusters"]=summary(actual)
    g["last_run"]=actual
    g.pop("queue",None)
    if not problems and passed>0:
        team.s["tested"]=snapshot(team.p)
        team.s["test_count"]=passed
    record(team,"Accepted",proposal["reason"])
    return True

def trial(team,files,base,changes,reason,charge=False,refine=True,require_http_gain=False,acceptance_first=False):
    if acceptance_first and not team.s.get('case41'):raise ValueError('Missing independent checks')
    from .repair import is_test
    from .contracts import violations
    g=team.g
    key=stamp(files)
    if stamp(capture(team.p))!=key:
        raise ValueError("Project changed during diagnosis. Recheck files.")
    candidate=files.copy()
    for f,raw in changes.items():
        if len(raw.encode())>160000:
            raise ValueError("Oversized trial file")
        ast.parse(raw)
        if is_test(f):
            check_assertions(files[f].decode(),raw)
        candidate[f]=raw.encode()
    if all(ast.dump(ast.parse(files[f].decode()))==ast.dump(ast.parse(raw)) for f,raw in changes.items()):
        record(team,"Skipped","Formatting-only patch. No repair slot used.")
        return False
    fingerprint=stamp(candidate)
    problem=""
    report=None
    signature=digest(json.dumps({k:[digest(files[k].hex()),digest(v)] for k,v in changes.items()},sort_keys=True))
    if fingerprint in g.get("rejected_patches",[]) or signature in g.get("rejected_edits",[]):
        record(team,"Skipped","Previously rejected patch. No repair slot used.")
        return False
    from . import guard
    for f,raw in changes.items():
        from . import httpcheck
        issue=guard.regression(files[f].decode(),raw) or httpcheck.exception_risk(files[f].decode(),raw)
        if not issue and not is_test(f):
            from . import evidence48
            issue=evidence48.regression(team.s.get("contract41") or g.get("task",""),files[f].decode(),raw)
        if issue:
            problem=issue
            break
    problems=set() if problem else violations(candidate)-violations(files)
    if problems:
        problem="New interface mismatch • "+sorted(problems)[0]
    if not problem:
        print("Proposed repair •",clean(reason)[:200])
        if team.a.policy!="none":
            for f,raw in changes.items():
                print(clean("\n".join(difflib.unified_diff(files[f].decode().splitlines(),raw.splitlines(),fromfile=f,tofile=f,lineterm=""))))
        ids=getattr(team,"targets",[]) if base["count"]>=10 else []
        if ids:
            if not team.a.approve(f"Candidate • run {len(ids)} focused tests then full discovery in temporary copies UNSANDBOXED and share failures?",shell=True):
                raise ValueError("Trial declined. Saved proposal retained.")
            try:
                subset=run(team,candidate,"Focused",targets=ids,approved=True)
            except TrialTimeout as exc:
                problem=str(exc)
                subset={"ok":[],"errors":[]}
            if not problem and not set(ids).intersection(subset["ok"]) and g.get("target_size",len(ids))==len(ids):
                problem="Targeted tests did not improve"
                report=subset
        if not problem:
            try:
                report=run(team,candidate,"Candidate",approved=bool(ids))
                problem=compare(base,report,acceptance_first)
                held=set(g.get("disputes48",{}))
                fixed=set(report["ok"])-set(base["ok"])
                if not problem and held and fixed and fixed<=held:
                    problem="Only disputed assertions improved. Contract review required"
            except TrialTimeout as exc:
                problem=str(exc)
        if not problem and g.get("examples"):
            from .coordination import probe
            problem=probe(team,candidate,sorted({e["file"] for e in g["examples"]}),g["examples"])
    if not problem and g.get("http37"):
        team.trial_http38=[]
        problem=httpcheck.regression(team,files,candidate)
        if not problem and require_http_gain and len(team.trial_http38)<=g["http37"]["results"].count(""):
            problem="No independent HTTP check improved"
    if not problem and g.get("plan_source")=="local inventory":
        passed=guard.baseline(team,files)
        lost=passed-guard.verify(team,candidate)
        if lost: problem="Independent requirement lost • "+", ".join(sorted(lost))
    verified=None
    if not problem and team.s.get("case41"):
        from . import childcheck
        initial=childcheck.evidence(team,files,"baseline")
        verified=childcheck.evidence(team,candidate,"candidate")
        if not childcheck.compare(initial,verified):
            problem="Independent benchmark check lost"
        elif acceptance_first and verified["passed"]<=initial["passed"]:
            problem="No independent check improved"
    if problem and report and refine:
        from . import diagnostics
        sources={f:raw.decode() for f,raw in candidate.items() if f.endswith(".py")}
        evidence="\n".join(i+" "+t for i,t in report["errors"])
        fix=diagnostics.json_repair(sources,diagnostics.trees(sources),evidence)
        if fix and set(fix)<=set(changes):
            corrected=dict(changes,**fix)
            print("Local refinement • dataclass JSON serialization in candidate")
            return trial(team,files,base,corrected,reason+" + JSON serialization",charge=charge,refine=False,require_http_gain=require_http_gain)
    if charge:
        rounds.charge(g,charge=="local")
    if problem:
        g["rejected_edits"]=(g.get("rejected_edits",[])+[signature])[-32:]
        g["rejected_patches"]=(g.get("rejected_patches",[])+[fingerprint])[-16:]
        g["last_diagnosis"]=clean(reason+" rejected: "+problem)[:400]
        record(team,"Rejected",problem)
        return False
    g["candidate"]=dict(stamp=key,changes=changes,reason=clean(reason)[:220])
    if acceptance_first:g["candidate"]["acceptance_first"]=True
    if verified:g["candidate"]["acceptance42"]=verified
    if len(changes)>1 or g.get("http37") or verified:
        g["candidate"].update(paired_passes=report["ok"],paired_http=getattr(team,"trial_http38",[]))
    for f,raw in changes.items():
        j=g["jobs"][f]
        j.update(base=j["done"],draft=raw)
    team.save("running")
    team.preview_stamp=key
    return promote(team)
