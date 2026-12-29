"""Local recovery. No inference calls or model-supplied changes to assertions."""
import difflib
from hashlib import sha256
from . import trials,guard,coordination,rounds
from .project import clean,digest

def inventory(team):
    return team.g.get("plan_source")=="local inventory"

def checks(team,files):
    if inventory(team):
        passed=guard.verify(team,files)
        print(f"Independent inventory checks • {len(passed)}/8 passed")
        return len(passed)==8
    examples=team.g.get("examples",[])
    if not examples:
        raise ValueError("No saved acceptance examples. Independent verification unavailable.")
    modules=sorted({row["file"] for row in examples})
    if any(m not in files for m in modules):
        raise ValueError("Missing acceptance module")
    error=coordination.probe(team,files,modules,examples)
    if error:
        print("Acceptance check failed •",clean(error)[-350:])
        return False
    print("Saved acceptance examples passed •",len(examples))
    return True

def previous(team,files):
    from .repair import is_test
    for item in reversed(team.s.get("undo",[])):
        name=item["path"]
        if (name in team.g["jobs"] and name in files and name.endswith(".py")
                and not is_test(name) and item.get("before")
                and digest(files[name].decode())==item["after"]):
            yield name,item["before"]

def reviewed(team,files):
    from .inventory_delta import EDITS
    changes={}
    for name,(expected,edits) in EDITS.items():
        raw=files.get(name,b"")
        if name not in team.g["jobs"] or name not in files:
            raise ValueError("Reviewed patch does not match "+name+". Nothing written.")
        if name=="validation.py" and sha256(raw).hexdigest()!=expected:
            raw=next((old.encode() for f,old in previous(team,files)
                      if f==name and sha256(old.encode()).hexdigest()==expected),b"")
        if sha256(raw).hexdigest()!=expected:
            raise ValueError("Reviewed patch does not match "+name+". Nothing written.")
        lines=raw.decode().splitlines(True)
        for start,end,text in reversed(edits):
            lines[start:end]=[text]
        updated="".join(lines)
        if updated.encode()!=files[name]:
            changes[name]=updated
    return changes

def recover(team):
    g=team.g
    if g.get("state")!="paused" or not g.get("jobs") or any(g.get(k) for k in ("candidate","queue","promoting")):
        raise ValueError("Requires a paused swarm with no queued edits.")
    files=trials.capture(team.p)
    for f,j in g["jobs"].items():
        if "draft" in j or f not in files or j.get("done")!=digest(files[f].decode()):
            raise ValueError("Unfinished or externally changed file • "+f)
    rounds.require(team,True)
    satisfied=checks(team,files)
    if satisfied:
        print("Saved checks pass. No rollback justified.")
        return
    base=trials.run(team,files,"Recovery baseline")
    if not base["count"]:
        raise ValueError("No baseline tests")
    if inventory(team):
        options=[reviewed(team,files)]
        print("Reviewed inventory migration • opening movements, price units, threshold fixtures, CLI coverage and implementation fixes")
    else:
        options=({f:old} for f,old in previous(team,files))
    for changes in options:
        rounds.require(team,True)
        for f,new in changes.items():
            print(clean("".join(difflib.unified_diff(files[f].decode().splitlines(True),new.splitlines(True),fromfile=f,tofile=f))))
        if not team.a.approve("Trial these specific changes in a temporary copy?"):
            raise ValueError("Recovery declined")
        proposed={**files,**{k:v.encode() for k,v in changes.items()}}
        rounds.charge(g,True)
        team.p.save()
        if not checks(team,proposed):
            continue
        report=trials.run(team,proposed,"Recovery candidate")
        problem=compare(base,report)
        if problem:
            print("Rejected •",problem)
            continue
        if trials.stamp(trials.capture(team.p))!=trials.stamp(files):
            raise ValueError("Workspace changed during recovery")
        if not team.a.approve("Apply verified recovery and run live tests?"):
            raise ValueError("Recovery declined")
        g["baseline"]=dict(stamp=trials.stamp(files),results=base)
        g["candidate"]=dict(stamp=trials.stamp(files),changes=changes,reason="Local contract recovery",recovery=True)
        for f,new in changes.items():
            g["jobs"][f].update(base=g["jobs"][f]["done"],draft=new)
        team.save("running")
        if trials.promote(team):
            g.pop("audit",None)
            g.pop("independent",None)
            team.save("paused","Local recovery verified")
            print("Local verification passed. Final review pending. Use /status.")
        return
    print("No safe local recovery found. Project unchanged.")

def compare(base,report):
    if report["errors"] or report["skipped"] or not report["count"]:
        return "Recovery requires a clean suite"
    problem=trials.compare(base,report)
    if not base["errors"] and problem=="No failing test fixed":
        return ""
    return problem
