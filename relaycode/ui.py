"""Compact command-line views. ANSI is limited to interactive output."""
from . import rounds
import difflib
import shutil
import textwrap
from .project import clean
from .terminal import paint

AQUA="1;36"
DIM="2"
GOLD="1;33"
GREEN="1;32"

def width():
    return max(28,min(84,shutil.get_terminal_size((78,24)).columns-2))

def plain(s):
    return " ".join(clean(str(s)).split())

def short(s,n=None):
    s=plain(s)
    n=n or width()-2
    return s if len(s)<=n else s[:n-1]+"…"

def title(name,aside=""):
    n=width()
    print()
    left="  "+name
    if len(left)+len(aside)+3>n:
        print(paint(short(name),AQUA))
        if aside: print("  "+short(aside))
    else:
        print(paint(left,AQUA)+" "*(n-len(left)-len(aside))+paint(aside,DIM))
    print(paint("  "+"─"*(n-2),DIM))

def note(s):
    print(textwrap.fill(clean(str(s)).replace("\n"," ").strip(),width=width(),initial_indent="  ",subsequent_indent="  "))

def header(root):
    title("RelayCode","v0.50.2")
    note(root)
    note("Enabled providers may receive tasks, notes, tool output and skills.")
    note("Local history includes prompts and excerpts. Commands run with your privileges.")

def duration(n):
    n=int(n)
    return f"{n//60}m {n%60:02}s" if n>=60 else f"{n}s"

def routes(router):
    if not router.routes:
        note("No routes available. Check /doctor or /refresh.")
        return
    waits=[router.wait(*r) for r in router.active()]
    if any(r in router.pending for r in router.routes):
        note("Inactive routes • see /models and use /probe before choosing them")
    ready=waits.count(0)
    message=f"{ready}/{len(router.routes)} routes eligible now • /models for verification"
    if ready<len(waits):
        message+=("   ·   " if width()>48 else "  ·  ")+("Next retry in " if width()>48 else "Retry ")+duration(min(x for x in waits if x))
    note(message)

def greeting(a):
    if a.s.get("pending") and a.s.get("swarm",{}).get("state") in ("running","testing","paused","planning","planned"):
        from .swarm import Swarm
        dashboard(Swarm(a))
    else:
        title("Continue" if a.s.get("pending") else "Start a task","/menu")
        if a.s.get("pending"):
            note(a.s["task"])
            note("/resume   Continue saved work")
        else:
            note("/plan   Explore a change")
            note("/code   Implement a task")
            note("/swarm  Split a task across agents")
        routes(a.r)
        note("/help   Commands      /settings   Approvals      /exit   Quit")

def test_line(report):
    n=report["count"]
    failed=len(report["errors"])
    skipped=len(report["skipped"])
    if "runtime_errors" not in report:
        passed=min(len(report["ok"]),max(0,n-failed-skipped))
        return f"Tests   {passed}/{n} passed (legacy estimate)   ·   {failed} failures/errors   ·   {skipped} skipped/expected"
    return (f"Tests   {len(report['ok'])}/{n} passed   ·   {report['failures']} failures   ·   "
            f"{report['runtime_errors']} errors   ·   {report['skips']} skipped"
            +(f"   ·   {report['expected']} expected failures" if report["expected"] else "")
            +(f"   ·   {report['unexpected']} unexpected successes" if report["unexpected"] else ""))

def dashboard(team,details=False):
    g=team.g
    if not g:
        note("Start with /swarm followed by a task.")
        return
    jobs=g.get("jobs",{})
    state=g.get("state","paused")
    title("Swarm • "+state,"/status")
    note(textwrap.shorten(plain(g.get("task","")),width=min(140,2*width()-8),placeholder="…"))
    done=sum("done" in j for j in jobs.values())
    total=len(jobs)
    bar=max(6,min(23,width()-26))
    size=int(bar*done/max(1,total))
    print("  "+paint("━"*size,GREEN)+paint("─"*(bar-size),DIM)+f"  {done}/{total} files applied")
    for path,job in jobs.items():
        chunk=job.get("chunks")
        if chunk:
            note(f"{path}   {len(chunk['names'])}/{chunk['total']} methods drafted • awaiting execution")
    baseline=g.get("baseline",{}).get("results") or g.get("last_run")
    if g.get("incremental"):
        note(f"Integration   {len(g.get('checked',[]))} modules checked   ·   {len(g.get('examples',[]))} examples planned")
    groups=g.get("clusters",{})
    if baseline:
        from .trials import summary
        groups=summary(baseline)
    if baseline:
        note(test_line(baseline))
    elif state=="complete" and team.s.get("tested"):
        note(f"Tests   {team.s.get('test_count','?')} verified")
    elif groups:
        note(f"Last run   {sum(groups.values())} failures/errors")
    if g.get("held_examples"):
        note(f"{len(g['held_examples'])} held acceptance checks • /swarm examples")
    note("Review   "+g.get("audit",{}).get("state","pending"))
    note(f"Session   {team.r.requests} requests   ·   {team.r.tokens:,} reported tokens")
    repairs=rounds.status(team)
    note(repairs+(f"   ·   {g.get('diagnoses',0)} diagnosis requests" if width()>50 else ""))
    if g.get("meter"):
        from .quota import usage
        note(f"Swarm requests   {usage(team)} / {team.s.get('swarm_budget') or 'unlimited'}   ·   /swarm budget N")
    if not g.get("jobs") or g.get("plan_source"):
        note(f"Planning   {g.get('plan_source','local selected' if g.get('blueprint') else 'pending')}   ·   {g.get('plan_used',0)}/{team.s.get('plan_limit',6)} requests")
        if not g.get("jobs") and g.get("plan_error"):
            note(g["plan_error"])
    cache=g.get("interface_work",{})
    if cache.get("v33"):
        note(f"SQLite repair   {cache.get('calls33',0)}/3 requests   ·   /swarm schema")
    if cache.get("changes"):
        note("Saved trial edits   "+", ".join(cache["changes"]))
    if cache.get("reprobe"):
        note("Local recheck pending   /swarm preflight")
    elif cache.get("blocked"):
        note("Repeated patch failure   /swarm retry "+cache["blocked"])
    if g.get("joint_error") and not cache.get("reprobe"):
        note("Interface repair pending   "+short((g["joint_error"].strip().splitlines() or [""])[-1],width()-32))
    if g.get("blocked"):
        note("Held for dependencies   "+", ".join(g["blocked"]))
    if g.get("upstream"):
        note("Checked dependency edit   "+g["upstream"]["path"]+"   /resume to continue")
    for f,j in jobs.items():
        if j.get("halted") and "in init_db" in j.get("feedback",""):
            note("Database initialization blocked "+f+"   /resume to recheck")
            continue
        if j.get("halted") and "done" not in j:
            note("Repeated error   /swarm retry "+f)
    if g.get("queue"):
        note(f"{len(g['queue'])} saved proposals")
    if groups:
        note("/swarm audit   Inspect contract conflicts locally")
        print()
        for label,count in list(groups.items())[:None if details else 3]:
            print("  "+paint(f"{count:>3}  ",GOLD)+short(label,width()-7))
        if not details and len(groups)>3:
            note(f"+ {len(groups)-3} other groups   /swarm agents")
    if g.get("decisions"):
        print()
        note("Latest   "+g["decisions"][-1])
    routes(team.r)
    if details:
        title("Assignments",str(total)+" files")
        for f,j in jobs.items():
            phase="staged" if "draft" in j else "applied" if "done" in j else "pending"
            note(f"{phase:<8}  {f}   ·   {j.get('role','worker')}   ·   {j.get('route','unassigned')}")
            if j.get("imports"): note("Imports   "+", ".join(j["imports"]))
            if j.get("rejected") or j.get("unavailable"):
                note(f"Rejected {j.get('rejected',0)}   Unavailable {j.get('unavailable',0)}")
            if phase=="pending" and j.get("feedback"): note(j["feedback"])
        for p,m in team.r.routes:
            wait=team.r.wait(p,m)
            if wait: note(p+"  "+m+"   "+duration(wait))
    print()
    if state=="complete":
        note("Run /swarm checks for review findings.")
    elif state!="cancelled":
        if g.get("candidate"): note("/resume   Apply staged repair     /swarm discard   Drop it")
        elif width()<59: note("/resume    /agents    /menu")
        else: note("/resume   Continue     /swarm agents   Details     /menu   Options")

SECTIONS={
"work":[("/plan TASK","Explore and plan"),("/code TASK","Implement changes"),("/swarm TASK","Delegate work"),("/resume","Continue paused work"),("/status","Show progress"),("/test","Run unittest"),("/diff","Show last edit"),("/undo","Revert last edit"),("/cancel","Cancel current task")],
"swarm":[("/swarm audit","Local contract audit"),("/swarm diagnose","Offline failure diagnosis"),("/swarm agents","Assignments and cooldowns"),("/swarm retry FILE","Unblock a repeated failure"),("/swarm checks","Saved findings"),("/swarm review","New review"),("/swarm checkpoint","Back up files"),("/swarm debug 1|2","Debugger count"),("/swarm repairs","Show local and model limits"),("/swarm repairs local +5","Add local trials"),("/swarm repairs model +5","Add model trials"),("/swarm calls N","Diagnosis limit per resume"),("/swarm discard","Drop staged and queued edits")],
"setup":[("/keys","Manage saved provider keys"),("/settings","Choose approvals"),("/models","List stable route IDs"),("/model","Choose a number or exact name"),("/probe","Check one model, provider or all"),("/ask","Plain text without tools"),("/limits","Check wait times"),("/doctor","Check providers"),("/refresh","Refresh providers"),("/usage","Session usage"),("/skills","Approved skills"),("/memory","Read project notes"),("/exit","Save and quit")]}

def help_view(arg,full):
    if arg=="all":
        print(full)
        return
    for group,items in SECTIONS.items():
        if arg and arg!=group: continue
        title(group.capitalize(),"/help "+group)
        for cmd,desc in items:
            if width()<48: note(cmd+"  "+desc)
            else: print("  "+paint(cmd.ljust(21),AQUA)+desc)
    note("/help all   Full reference     /menu   Numbered choices")

def menu(a):
    choices=[("View progress","/status"),("Run tests","/test"),("Show workers","/swarm agents"),
             ("Choose approvals","/settings"),("Available models","/models"),("Show help","/help")]
    if a.s.get("pending"): choices.insert(0,("Resume saved work","/resume"))
    else: choices[:0]=[("Plan a task","/plan"),("Code a task","/code"),("Start a swarm","/swarm")]
    title("Choose an action","Enter to go back")
    for i,(label,cmd) in enumerate(choices,1):
        if width()<len(label)+len(cmd)+7:
            note(str(i)+"  "+label)
        else:
            print("  "+paint(str(i),AQUA)+"  "+label+paint("  "+cmd,DIM))
    answer=input("  Choice › ").strip()
    if not answer: return ""
    if answer not in map(str,range(1,len(choices)+1)):
        note("Choose a number from the menu.")
        return ""
    cmd=choices[int(answer)-1][1]
    if cmd in ("/plan","/code","/swarm"):
        task=input("  Task › ").strip()
        return cmd+" "+task if task else ""
    return cmd

def unknown(cmd,commands):
    match=difflib.get_close_matches(cmd,commands,1,0.55)
    note("Unknown command. "+("Did you mean "+match[0]+"?" if match else "Use /help or /menu."))
