"""Per-project preferences and bounded work records."""
import hashlib
import json
from pathlib import Path
from .project import atomic, clean
from .verification import needs_tests, targets, missing_files, snapshot

OPTIONS = {"all":"Approve every tool step", "shell":"Approve only shell commands and tests",
           "none":"No approval prompts"}


def settings_file(home, root):
    return home/"preferences"/(hashlib.sha256(str(root.resolve()).encode()).hexdigest()+".json")


def load_policy(home,root):
    try:
        name=json.loads(settings_file(home,root).read_text())["approvals"]
        return name if name in OPTIONS else "all"
    except (ValueError,OSError,TypeError,KeyError):
        return "all"


def configure(agent,arg):
    from . import ui
    ui.title("Approval settings",agent.p.root.name)
    for i,(key,label) in enumerate(OPTIONS.items(),1):
        ui.note(("● " if key==agent.policy else "○ ")+str(i)+"   "+key.ljust(7)+label)
    ui.note("Shell and none allow automatic edits and sharing. None also runs unsandboxed commands.")
    ui.note("Saved for this project. Choose all to restore prompts.")
    choice=(arg or input("Select 1–3 or Enter to keep current › ")).strip().lower()
    choice=dict(zip("123",OPTIONS)).get(choice,choice)
    if choice in OPTIONS:
        atomic(settings_file(agent.p.home,agent.p.root),json.dumps({"approvals":choice}))
        agent.policy=choice
        agent.p.permissions="ask"
        agent.p.shared.clear()
    elif choice:
        print("Unknown setting. No change.")
    print("Active •",OPTIONS[agent.policy])


def checklist(p):
    if not p.state.get("task"):
        return []
    s=p.state
    files=set(targets(s["task"])) | set(s.get("written",[]))
    result=[]
    for name in sorted(files):
        try:
            present=p.path(name).is_file()
        except (ValueError,OSError):
            present=False
        result.append(("[x] " if present else "[ ] ")+name)
    if needs_tests(s["task"]) or s.get("tested"):
        ok=s.get("tested") and s["tested"]==snapshot(p)
        result.append(("[x] " if ok else "[ ] ")+"Test run on current snapshot")
    result.append(("[ ] " if s["pending"] else "[x] ")+"Final review")
    return result


def signature(p,action):
    if action["action"]=="run":
        data=("run",action["argv"])
    elif action["action"] in ("create_file","edit","replace_file"):
        data=action
    else:
        return ""
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def duplicate(p,a):
    key=signature(p,a)
    old=p.state.get("completed",{}).get(key)
    if old is None:
        return False
    if a["action"]=="run":
        return old==p.state.get("revision",0) and p.state.get("last_command")==key
    file=p.path(a["path"])
    return file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest()==old


def record_success(p,a,result):
    s=p.state
    key=signature(p,a)
    if not key:
        return
    if a["action"]=="run":
        if not result.startswith("Exit 0 "):
            return
        s["last_command"]=key
        stamp=s.get("revision",0)
    elif result.startswith("Applied edit to "):
        stamp=hashlib.sha256(p.path(a["path"]).read_bytes()).hexdigest()
        s["revision"]=s.get("revision",0)+1
    else:
        return
    records=s.setdefault("completed",{})
    records[key]=stamp
    if len(records)>100:
        records.pop(next(iter(records)))
