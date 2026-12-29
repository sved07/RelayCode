"""Coordinate implementation edits against one snapshot and a durable rollback journal."""
from . import rounds
import difflib
import re
from . import contracts,linkage,scheduler,trials,ui,upstream
from .project import digest,clean,atomic
from .quality import test_file

def migrate(team):
    for f,j in team.g["jobs"].items():
        if "done" in j or "draft" in j or j.get("linked_once") or test_file(f): continue
        msg=j.get("feedback","")
        if not ("unexpected keyword argument" in msg or "calls missing" in msg or "cannot unpack" in msg): continue
        j["linked_once"]=True
        j["halted"]=False
        j["same_error"]=0
        j["feedback"]="Follow the actual dependency signatures. Use named result fields instead of tuple unpacking. "+msg
        ui.note("Restoring interface check   "+f+"   Previous release discarded its draft")
        team.save("running")

def rollback(team):
    g=team.g
    journal=g["joint_write"]
    for f,row in reversed(list(journal["files"].items())):
        p=team.p.path(f)
        raw=p.read_bytes().decode() if p.exists() else None
        if raw==row["before"]: continue
        if raw is None or digest(raw)!=row["after"]:
            raise ValueError("External change during repair. Review "+f+" before recovery.")
        if row["before"] is None: p.unlink()
        else: atomic(p,row["before"])
        team.p.seen.pop(p,None)
    team.s["undo"]=journal["undo"]
    g.pop("joint_write")
    team.save("paused","Rolled back interrupted interface repair")

def commit(team,base,updates):
    g=team.g
    rows={}
    for f,text in updates.items():
        j=g["jobs"][f]
        p=team.p.path(f)
        raw=p.read_bytes().decode() if p.exists() else None
        if (digest(raw) if raw is not None else None)!=j.get("done",j.get("base")):
            raise ValueError("Changed during interface check • "+f)
        if text==raw: continue
        rows[f]=dict(before=raw,after=digest(text))
        print(clean("\n".join(difflib.unified_diff((raw or "").splitlines(),text.splitlines(),fromfile=f,tofile=f,lineterm=""))))
        if not team.a.approve("Apply as part of verified interface repair • "+f+"?"):
            raise ValueError("Edit declined. No files changed.")
    if trials.stamp(trials.capture(team.p))!=base: raise ValueError("Project changed during checks. Drafts retained.")
    g["joint_write"]=dict(files=rows,undo=team.s.get("undo",[]))
    team.save("running")
    try:
        for f,row in rows.items():
            p=team.p.path(f)
            if (p.read_bytes().decode() if p.exists() else None)!=row["before"]:
                raise ValueError("External edit during repair • "+f)
            if row["before"] is not None:
                team.p.seen[p]=digest(row["before"])
            op="create_file" if row["before"] is None else "replace_file"
            team.p.previewed=True
            try:
                result=team.p.tool(dict(action=op,path=f,content=updates[f]),lambda _:True)
            finally:
                team.p.previewed=False
            if not result.startswith("Applied edit"): raise ValueError(result)
        for f,text in updates.items():
            if team.p.path(f).read_bytes()!=text.encode(): raise ValueError("Verification failed • "+f)
    except BaseException:
        rollback(team)
        raise
    for f,text in updates.items():
        j=g["jobs"][f]
        j["done"]=digest(text)
        j.pop("draft",None)
        upstream.unlock(j)
        if f not in team.s["written"]: team.s["written"].append(f)
    team.s["step"]=team.s.get("step",0)+len(rows)
    team.s.pop("tested",None)
    for k in ("joint_write","joint_error","baseline","checked_stamp","interface_work"): g.pop(k,None)
    team.save("running","Verified interface repair • "+", ".join(updates))

def snapshot_id(base,scope,g):
    return digest(repr((base,sorted((k,digest(v)) for k,v in scope.items()),g.get("rules"),g.get("examples"),"0.19")))

def check(team,sources,drafts,modules,runtime=""):
    from . import coordination,repair,focused,architecture,coord33,sqlschema
    g=team.g
    jobs=g["jobs"]
    if not modules: return False
    available={**sources,**{f:drafts[f] for f in modules}}
    files={f:s for f,s in available.items() if not test_file(f) and re.fullmatch(r"[a-zA-Z_]\w*\.py",f)
           and f not in ("__main__.py","setup.py")}
    relevant=set(modules)
    for _ in range(len(files)):
        parents={dep for f in relevant for dep in scheduler.edges(jobs[f]) if dep in files}
        if parents<=relevant: break
        relevant.update(parents)
    scope={f:s for f,s in files.items() if f in relevant}
    def inspect(current):
        msgs,edits=linkage.inspect_files(current)
        msgs.update(contracts.violations(current))
        msgs.update(architecture.gaps(jobs,current))
        extra=coord33.issues(current,jobs)
        msgs.update(extra)
        if not edits: edits=coord33.local(team,current,extra)
        from . import adapters
        if not edits: edits=adapters.local(jobs,current,msgs)
        if not edits: edits=architecture.forward(current,msgs)
        return sorted(msgs),edits
    problems,local=inspect(scope)
    repeated=any(jobs[f].get("rejected",0)>0 for f in modules)
    if not runtime and not (g.get("interface_work") or local or coord33.issues(scope,jobs) or architecture.gaps(jobs,scope) or architecture.additions(problems,scope,jobs) or any("constructor " in x or "cannot unpack" in x or "calls missing" in x or "unexpected keyword" in x for x in problems)
                            or (problems and repeated)): return False
    if not any(rounds.limit(team.s,k) for k in (True,False)): return False
    snapshot=trials.capture(team.p)
    base=trials.stamp(snapshot)
    for f in scope:
        if f in sources and snapshot.get(f)!=sources[f].encode(): raise ValueError("External edit • "+f)
    identity=snapshot_id(base,scope,g)
    cache=g.get("interface_work",{})
    if cache.get("id")!=identity:
        cache=g["interface_work"]=dict(id=identity,scope=list(scope),changes={},rejections={},steps=0)
    if not cache.get("adapter_version") and any(" missing declared API " in x for x in problems):
        cache.update(adapter_version=1,rejections={},steps=0)
        cache.pop("blocked",None)
    current={**scope,**cache["changes"]}
    sqlite=bool(coord33.schema(scope))
    coordinated=sqlite and bool(cache.get("coordinated") or coord33.issues(scope,jobs)
                                or g.get("insert_defaults") or runtime or cache.get("runtime"))
    if coordinated: cache["coordinated"]=True
    if sqlite and not cache.get("v33"):
        cache.update(v33=True,steps=0,rejections={})
        cache.pop("blocked",None)
    if cache["changes"]:
        ui.note("Restoring partial repairs   "+", ".join(cache["changes"]))
        problems,local=inspect(current)
        runtime=cache.get("runtime","")
    elif sqlite and not runtime: runtime=cache.get("runtime","")
    from . import fixtures
    if ("Borrower not found" in runtime and not cache.get("fixture34")
            and any(fixtures.checkout(c) for c in g.get("examples",[]) if c["file"] in modules)):
        ui.note("Rechecking saved checkout locally before requesting a code repair")
        cache.update(reprobe=True,local_pending=True)
        runtime=""
    def save_progress():
        cache["changes"]={f:s for f,s in current.items() if s!=scope[f]}
        cache["runtime"]=runtime
        team.save("running")
    checks=scheduler.order(jobs,[f for f in files if f in relevant or f in g.get("checked",[])])
    for _ in range(12):
        if runtime:
            failed=upstream.owner(runtime,current)
            if failed in modules:
                corrected=sqlschema.repair_import(current[failed],runtime)
                if corrected: local[failed]=corrected
        local_trial=bool(local) or bool(cache.get("local_pending"))
        rounds.require(team,local_trial)
        evidence="\n".join([*problems,runtime]).strip()
        g["joint_error"]=clean(evidence)[-350:]
        team.save("running")
        changed={}
        if local:
            changed.update(local)
            cache["local_pending"]=True
            ui.note("Local interface repair • "+", ".join(local))
        elif evidence:
            if cache["steps"]>=8:
                cache["blocked"]=modules[0]
                raise ValueError("Interface diagnosis paused after 8 proposals. See /swarm audit and /status.")
            owner=upstream.owner(evidence,scope)
            targets=list(dict.fromkeys(([owner] if owner else [])+
                    [x.split()[0] for x in problems if x.split()[0] in scope]+modules))
            targets=[f for f in targets if f in scope][:3]
            if not targets: raise ValueError("No eligible repair target")
            missing=architecture.additions(problems,current,jobs)
            path=next(iter(missing),targets[0])
            add=sorted(missing.get(path,[]))
            if sqlite:
                original_budget=getattr(team.r,"budget",None)
                if cache.get("calls33",0)>=3:
                    cache["blocked"]=path
                    raise ValueError("Interface request limit reached. Use /swarm schema then /swarm retry "+path)
            if coordinated and not add:
                if cache.get("stalls33",0)>=2:
                    cache["blocked"]=path
                    raise ValueError("Two repairs without progress. Inspect /swarm schema before /swarm retry "+path)
                ui.note("Coordinated repair • "+path)
                try:
                    team.r.budget=coord33.Limit(team,cache,path)
                    try:
                        changed=coord33.propose(team,current,path,evidence,cache,modules)
                    finally:
                        team.r.budget=original_budget
                except (SyntaxError,KeyError,TypeError,ValueError) as exc:
                    if str(exc).startswith(("No debugger","Read declined","No eligible","All routes","Diagnosis budget")): raise
                    cache["feedback33"]=clean(str(exc))[:280]
                    cache["stalls33"]=cache.get("stalls33",0)+1
                    ui.note("Rejected • "+cache["feedback33"])
                    save_progress()
                    continue
                key=digest(evidence)
                cache["steps"]+=1
            else:
                # Give the debugger one file, and signatures for everything else.
                context=[]
                for f,s in current.items():
                    if f!=path and team.a.approve("Share public API for debugging • "+f+"?"):
                        context.append(f+"\n"+repair.interfaces(s)[:1400])
                context.append("Assignment: "+jobs[path].get("goal","")[:650])
                ui.note("Focused repair   "+path)
                if sqlite: team.r.budget=coord33.Limit(team,cache,path)
                try:
                    key,updated=focused.propose(team,path,current[path],evidence,"\n".join(context),path in modules,cache["rejections"],add)
                finally:
                    if sqlite: team.r.budget=original_budget
                cache["steps"]+=1
                if updated is None:
                    save_progress()
                    continue
                changed[path]=updated
            trial={**current,**changed}
            next_problems,_=inspect(trial)
            same=problems and next_problems and set(problems)<=set(next_problems)
            if coordinated and not add:
                same=bool(next_problems) and len(next_problems)>=len(problems)
            if same or trial==scope:
                if sqlite:
                    cache["stalls33"]=cache.get("stalls33",0)+1
                    cache["feedback33"]="No reduction in issues: "+" | ".join(next_problems)[:420]
                cache["rejections"][key]=cache["rejections"].get(key,0)+1
                g["patch_feedback"]="The proposed change left the same interface failures. Address the reported caller."
                save_progress()
                continue
        before_runtime=runtime
        current.update(changed)
        problems,local=inspect(current)
        runtime=""
        save_progress()
        if problems:
            cache.pop("local_pending",None)
            continue
        candidate={**snapshot,**{f:s.encode() for f,s in current.items()}}
        key=trials.stamp(candidate)
        if not cache.get("reprobe") and key in g.get("joint_failed",{}):
            if sqlite: cache["stalls33"]=cache.get("stalls33",0)+1
            cache.pop("local_pending",None)
            runtime=g["joint_failed"][key]
            save_progress()
            continue
        runtime=coordination.probe(team,candidate,checks,g.get("examples",[]))
        cache.pop("local_pending",None)
        if cache.pop("reprobe",False):
            cache["fixture34"]=True
            if runtime:
                cache["runtime"]=clean(runtime)[-900:]
                g["joint_error"]=clean(runtime)[-350:]
                team.save("paused")
                raise ValueError("Local acceptance recheck failed • "+g["joint_error"].splitlines()[-1]+" • /swarm schema")
        rounds.charge(g,local_trial)
        if runtime:
            if sqlite and before_runtime and runtime.splitlines()[-1]==before_runtime.splitlines()[-1]:
                cache["stalls33"]=cache.get("stalls33",0)+1
            g.setdefault("joint_failed",{})[key]=clean(runtime)[-900:]
            g["joint_error"]=clean(runtime)[-350:]
            save_progress()
            continue
        updates={f:s for f,s in current.items() if f in modules or s!=sources.get(f)}
        commit(team,base,updates)
        g["checked"]=list(dict.fromkeys(g.get("checked",[])+checks))
        team.save("running")
        ui.note("Interface checks passed   "+", ".join(updates))
        return True
    raise ValueError("Interface repair paused. Original files and drafts retained. "+g["joint_error"][-160:])
