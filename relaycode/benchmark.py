"""Cross-project benchmarks. Evidence stays outside generated projects."""
import ast
from urllib.error import HTTPError
from contextlib import closing
import json
from pathlib import Path
import pkgutil
import sqlite3
import time
from . import quota, trials, fresh45
from .project import Project, atomic, clean, digest
from .router import Router, request
from .swarm import Swarm

CASES={
"scheduler":("Scheduler","Build a concurrent task scheduler. scheduler.py exports run_tasks(tasks, workers) taking zero-argument callables. Use a fixed thread pool with at most workers threads, overlap independent tasks, run each once, return a list in input order including [] for no tasks, propagate original exceptions and raise ValueError for workers below 1."),
"markdown":("Markdown","Build a static site generator. sitegen.py exports build(src, dst) taking pathlib.Path directories. Recursively convert UTF-8 .md files to matching .html paths under dst, creating directories, replacing old pages, ignoring other files. Use plain h1 through h3 tags for # headings, p tags for blank-line separated paragraphs, strong tags for **bold**, escape raw HTML and ampersands."),
"proxy":("Proxy","Build a fixed-origin HTTP caching reverse proxy. proxy.py exports start_proxy(origin, capacity) returning a running background ThreadingHTTPServer on 127.0.0.1 port 0 with shutdown and server_close. Forward GET only to the given loopback origin, preserve path, query, status, binary bytes and Content-Type. Cache only 200 responses using thread-safe least recently used eviction by entry count. No external network."),
"versions":("Versions","Build a miniature persistent version control system. versions.py exports Repo(root) taking a pathlib.Path directory. commit(files) stores an immutable full snapshot of relative path strings to bytes and returns a unique string ID. history() returns IDs oldest first. read(rev,path) returns bytes or raises KeyError for missing files. diff(a,b) returns sorted paths added, changed or removed. Reopening preserves history."),
"analysis":("Analysis","Build a CSV data analysis CLI. python3 analyze.py FILE COLUMN reads UTF-8 CSV with quoted values and a header. Write only one JSON object with exactly count,min,max,mean,median as numbers for that column. Ignore blank values. Exit nonzero on missing column, empty data, nonnumeric or nonfinite values. Handle negatives and even-sized samples.")
}
COMMON=" Use only Python standard library. Put modules at project root. Include at least 8 distinct meaningful unittest tests in test_*.py files and a README.md with runnable examples. Execute and verify tests. Do not create packaging files."
LIMIT=40
TOKENS=60000
VERSION="rc40-v1"


def suite(rows):
    if set(rows) & fresh45.CASES.keys():
        if not set(rows)<=fresh45.CASES.keys():raise ValueError("Mixed benchmark suites")
        return fresh45.CASES
    return CASES


def definition(name):
    return (fresh45.CASES if name in fresh45.CASES else CASES)[name]


class Meter:
    """Wrap every worker's transport and retain missing usage, even on interruption."""
    def __init__(self,home,key,transport=None):
        self.path=home/"benchmarks.sqlite"
        self.key=key
        self.transport=transport or request
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS calls (run TEXT, tokens INTEGER)")

            db.execute("CREATE TABLE IF NOT EXISTS outcomes46 (request_id INTEGER PRIMARY KEY, outcome TEXT)")

    def missing(self):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("""SELECT coalesce(o.outcome,'unclassified'), count(*)
                FROM calls c LEFT JOIN outcomes46 o ON c.rowid=o.request_id
                WHERE c.run=? AND c.tokens IS NULL GROUP BY 1""",(self.key,)))

    def totals(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*),count(tokens),coalesce(sum(tokens),0) FROM calls WHERE run=?",(self.key,)).fetchone()

    def __call__(self,provider,body=None):
        if body is None:return self.transport(provider)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("BEGIN IMMEDIATE")
            n,t=db.execute("SELECT count(*),coalesce(sum(tokens),0) FROM calls WHERE run=?",(self.key,)).fetchone()
            if n>=LIMIT or t>=TOKENS:raise quota.Exhausted("Benchmark limit reached")
            row=db.execute("INSERT INTO calls VALUES (?,NULL)",(self.key,)).lastrowid
        try:
            reply=self.transport(provider,body)
        except Exception as exc:
            outcome=("HTTP "+str(exc.code)) if isinstance(exc,HTTPError) else "transport failure"
            with closing(sqlite3.connect(self.path)) as db,db:
                db.execute("INSERT OR REPLACE INTO outcomes46 VALUES (?,?)",(row,outcome))
            raise
        from .usage44 import total
        value=total(reply)
        if type(value) is int and 0<value<10**10:
            with closing(sqlite3.connect(self.path)) as db,db:
                db.execute("UPDATE calls SET tokens=? WHERE rowid=?",(value,row))
        else:
            with closing(sqlite3.connect(self.path)) as db,db:
                db.execute("INSERT OR REPLACE INTO outcomes46 VALUES (?,?)",(row,"response without usage"))
        return reply


def snapshot(root):
    files={}
    for f in root.rglob("*"):
        if f.is_symlink():raise ValueError("Benchmark projects cannot contain symlinks")
        if not f.is_file() or "__pycache__" in f.parts or f.suffix not in (".py",".md",".json",".txt",".csv",".html",".css"):continue
        if f.name=="agents.md":continue
        if f.stat().st_size>500000 or len(files)>=100:raise ValueError("Benchmark project exceeds copy limits")
        files[f.relative_to(root).as_posix()]=f.read_bytes()
    return files


def check(name,files,early=False):
    fresh=name in fresh45.CASES
    if fresh and early:raise ValueError("Fresh checks are reserved for evaluation")
    src=pkgutil.get_data("relaycode","benchcases45.py" if fresh else "benchcases.py")
    cls=definition(name)[0]
    mod="_relay_acceptance40"
    if mod+".py" in files:raise ValueError("Reserved acceptance filename")
    node=next(n for n in ast.parse(src).body if isinstance(n,ast.ClassDef) and n.name==cls)
    expected={mod+"."+cls+"."+n.name for n in node.body if isinstance(n,ast.FunctionDef) and n.name.startswith("test_")}
    result={}
    for label,targets in (("tests",()),("acceptance",[mod+"."+cls])):
        if early and not targets:continue
        copy=dict(files)
        if fresh and targets:
            copy={k:v for k,v in copy.items() if not Path(k).name.startswith("test_")}
        if targets:copy[mod+".py"]=src
        try:
            observe=fresh45.MODULES[name] if fresh and not targets else None
            run=trials.run(None,copy,label,targets=targets,approved=True,timeout=35,observe_module=observe)
            ok=set(run["ok"])
            valid=not run["skipped"] and not run["errors"] and len(ok)==run["count"]
            valid=valid and (ok==expected if targets else len(ok)>=8)
            result[label]=dict(passed=len(ok),total=len(expected) if targets else run["count"],
                               valid=valid,failed=sorted(expected-ok) if targets else [i for i,_ in run["errors"]][:20],
                               skipped=len(run["skipped"]))
            if observe:
                exercised=len(ok.intersection(run.get("observed",[])))
                result[label]["exercised"]=exercised
                result[label]["valid"] &= exercised>=8
                print("  Passing tests exercising",observe,"•",exercised,"of 8 required")
            if early and targets:
                result[label]["details"]=[clean(trials.exception_line(trace))[:180] for _,trace in run["errors"][:4]]
            for item in result[label]["failed"][:8]:print("  Check",clean(item)[:120])
        except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
            result[label]=dict(valid=False,error=type(exc).__name__)
            print(label,"incomplete",type(exc).__name__)
    return result


def eligible(row):
    return (not row.get("mixed_versions") and row.get("state")=="complete" and row.get("unchanged") and row.get("readme")
            and row.get("review_issues")==0 and row.get("tests",{}).get("valid",False)
            and row.get("acceptance",{}).get("valid",False)
            and 0<row["requests"]<=LIMIT and row["requests"]==row["measured"]==row["attempts"]
            and 0<row["tokens"]<=TOKENS)


def report(root,rows):
    print("\nProject     State       Tests    Checks   Requests   Tokens    Automated gates")
    count=0
    for name in suite(rows):
        row=rows.get(name)
        if not row:
            print(f"{name:11} not run")
            continue
        def score(key):
            r=row.get(key,{})
            return f"{r['passed']}/{r['total']}" if "passed" in r else "—"
        passed=bool(eligible(row))
        count+=passed
        tokens=str(row["tokens"])+("+" if row["measured"]!=row["requests"] else "")
        print(f"{name:11} {row['state']:11} {score('tests'):8} {score('acceptance'):8} {row['requests']:2}/40      {tokens:9} {'PASS' if passed else 'pending'}")
    if suite(rows) is fresh45.CASES:
        for name,row in rows.items():
            issues=[]
            for test in row.get("disputed_tests",[]):print("  Disputed •",clean(test))
            if row.get("mixed_versions"):issues.append("cross-version resume, diagnostic only")
            if row["state"]!="complete":issues.append(row["state"])
            if not row["unchanged"]:issues.append("changed outside run")
            if not row.get("readme"):issues.append("README missing")
            if row.get("review_issues")!=0:issues.append("review pending or flagged")
            if not row.get("tests",{}).get("valid"):issues.append("test coverage or results")
            if not row.get("acceptance",{}).get("valid"):issues.append("independent checks")
            if not 0<row["requests"]<=LIMIT:issues.append("request budget")
            if row["requests"]!=row["measured"] or row["measured"]!=row["attempts"]:issues.append("usage incomplete")
            if not 0<row["tokens"]<=TOKENS:issues.append("token budget or unknown")
            if issues:print("  "+name+" • "+", ".join(issues))
    print(f"{count}/5 passed automated gates · target 4/5 · + means incomplete token usage")
    measured=sum(r.get("measured",0) for r in rows.values())
    attempts=sum(r.get("attempts",r.get("requests",0)) for r in rows.values())
    tokens=sum(r.get("tokens",0) for r in rows.values())
    print(f"Usage coverage • {measured}/{attempts} attempts • {attempts-measured} unknown • {tokens:,} reported tokens")
    limited=sum(r.get("missing_usage",{}).get("HTTP 429",0) for r in rows.values())
    if limited:
        print(f"Unmeasured attempts • {limited} rate limited • {max(0,attempts-measured-limited)} other or unknown")
    for name,row in rows.items():
        if row.get("missing_usage"):print("  "+name+" • "+", ".join(f"{n} {reason}" for reason,n in row["missing_usage"].items()))
    print("Billing, test quality and absence of manual corrections require separate review.")
    print(root/"relay-results.json")


def save(root,rows):
    version=fresh45.VERSION if suite(rows) is fresh45.CASES else VERSION
    for row in rows.values():
        row["automated_pass"]=bool(eligible(row))
        row["usage_complete"]=row["requests"]==row["attempts"]==row["measured"] and row["requests"]>0
    data=dict(suite=version,projects=rows,automated_passes=sum(bool(eligible(r)) for r in rows.values()),
              target=4,billing="unverified",manual_review="required")
    atomic(root/"relay-results.json",json.dumps(data,indent=2)+"\n")


def contract(name):
    text=definition(name)[1]+COMMON
    if name in fresh45.CASES:text+=fresh45.TEST_RULE
    if name=="proxy":
        text+=" Use a fixed loopback connection per request, validate origin-form paths, preserve redirect responses without following them, and isolate each server's handler state and cache."
    if name=="versions":
        text+=" commit accepts a dict[str,bytes]. diff returns ONE sorted list[str] of all paths, never a tuple of groups."
    return text


def execute(root,name,rows,args,Agent,confirm):
    offline=getattr(args,"bench_recover",False)
    fresh=name in fresh45.CASES
    if fresh and offline:raise ValueError("Recovery disabled for clean evaluations")
    if offline and name not in rows:raise ValueError("Recovery needs an existing saved run")
    folder=root/name
    if folder.is_symlink():raise ValueError("Refusing linked project")
    old=rows.get(name)
    mixed=bool(fresh and old and (old.get("runner")!="0.50.2" or old.get("mixed_versions")))
    if mixed:print("Continuing a previous runner's session for diagnosis only •",name)
    if not old and folder.exists():raise ValueError("Choose a fresh suite directory. Existing folder "+name)
    if old and not folder.is_dir():raise ValueError("Missing project "+name)
    if old and old["state"]=="complete" and not args.bench_check:
        print(name,"already complete. Use --bench-check to verify again.")
        return
    if args.bench_check and not old:
        print(name,"not run")
        return
    home=Path.home()/".relaycode"
    if not folder.exists():folder.mkdir(mode=0o700)
    before=trials.stamp(snapshot(folder))
    unchanged=not old or (old["unchanged"] and old["stamp"]==before)
    if not unchanged and not args.bench_check and old["state"]!="interrupted":raise ValueError("Project changed outside the runner. Use --bench-check or a new suite.")
    if not args.bench_check:
        print("\n"+name.upper()+" · "+definition(name)[1])
    p=Project(folder,home)
    try:
        key=digest((fresh45.VERSION if fresh else VERSION)+str(folder))
        if old and p.state.get("benchmark40")!=key:raise ValueError("Missing benchmark session. Choose a new suite folder.")
        if not old and (p.state.get("task") or p.state.get("benchmark40")):
            raise ValueError("Previous session exists. Choose a fresh suite directory.")
        authoritative=contract(name)
        p.state.update(case41=None if fresh else name,case45=name if fresh else None,contract41=authoritative,benchmark40=key,swarm_budget=LIMIT,learning="off",review_mode="local",parallel=2)
        p.save()
        meter=Meter(home,key)
        router=Router(p.state["cooldown"],args.groq_free,meter,nvidia_free=getattr(args,"nvidia_free",False))
        agent=Agent(p,router,confirm)
        agent.policy=args.approvals or "shell"
        p.permissions="ask" if agent.policy=="all" else "remember"
        team=Swarm(agent)
        started=time.monotonic()
        if offline:
            from . import drafts,childcheck
            if not team.g:raise ValueError("No saved swarm")
            from . import gate43
            if gate43.recover(team,confirm):
                print("Verified contract repair. Resume online for remaining jobs.")
            elif childcheck.recover(team) or drafts.recover(team):
                print("Local recovery verified. Finishing without providers.")
                team.command("resume")
            else:
                print("No verified local repair applied. Existing report retained.")
                return

        if not args.bench_check and not offline:
            rows[name]=dict(runner="0.50.2",mixed_versions=mixed,state="interrupted",stamp=before,unchanged=unchanged,
                            attempts=meter.totals()[0],requests=quota.usage(team),
                            measured=meter.totals()[1],tokens=meter.totals()[2],
                            seconds=(old or {}).get("seconds",0))
            save(root,rows)
            for route,until in args.cooldowns41.items():
                router.cooldown[route]=max(until,router.cooldown.get(route,0))
            router.refresh()
            if router.active():
                team.command("resume" if team.g else authoritative)
                delay=min((router.wait(*route) for route in router.active()),default=0)
                while (team.g.get("state")=="paused" and 0<delay<=args.remaining41 and
                       team.g.get("route_pause",not fresh) and quota.usage(team)<LIMIT and meter.totals()[2]<TOKENS):
                    print("Waiting for a free route •",delay,"seconds")
                    args.remaining41-=delay
                    time.sleep(delay)
                    prior=router.requests
                    team.command("resume")
                    delay=min((router.wait(*route) for route in router.active()),default=0)
                    if router.requests==prior:break
                args.cooldowns41.update(router.cooldown)
                delay=min((router.wait(*route) for route in router.active()),default=0)
                if delay and team.g.get("state")=="paused":
                    print("Suite paused. Retry this command in",delay,"seconds.")
                    args.stop41=True
            else:
                print("No eligible provider routes. Check your free provider configuration.")
        files=snapshot(folder)
        attempts,measured,tokens=meter.totals()
        row=dict(runner="0.50.2",mixed_versions=mixed,state=team.g.get("state","unavailable"),attempts=attempts,requests=quota.usage(team),
                 measured=measured,tokens=tokens,stamp=trials.stamp(files),unchanged=unchanged,
                 readme=bool(files.get("README.md",b"").strip()),review_issues=team.g.get("audit",{}).get("issues"),
                 seconds=round((old or {}).get("seconds",0)+time.monotonic()-started,2))
        row["missing_usage"]=meter.missing()
        row["disputed_tests"]=list(team.g.get("disputes48",{}))
        rows[name]=row
        save(root,rows)
        if fresh and row["state"]!="complete":
            print("Independent checks deferred until completion.")
            return
        if any(f.endswith(".py") for f in files) and agent.approve("Run project tests and independent checks UNSANDBOXED in temporary copies?",shell=True):
            row.update(check(name,files))
            row["unchanged"] &= trials.stamp(snapshot(folder))==row["stamp"]
            save(root,rows)
    finally:p.db.close()


def main(args,Agent,confirm):
    mode=args.benchmark
    if mode=="list":
        for label,cases in [("fresh",fresh45.CASES),("all (legacy)",CASES)]:
            print("Suite •",label)
            for name in cases:print(name,"•",contract(name))
        return
    root=Path(args.directory).expanduser().resolve()
    fresh=mode=="fresh" or mode in fresh45.CASES
    path=root/"relay-results.json"
    if path.is_symlink():raise ValueError("Refusing linked report")
    if path.exists():
        data=json.loads(path.read_text())
        if not isinstance(data,dict) or data.get("suite") not in (VERSION,fresh45.VERSION,"rc45-v1"):raise ValueError("Use a new suite folder")
        if data["suite"]=="rc45-v1" and mode!="report":
            raise ValueError("Keep v0.45 results separate. Use v0.45 for that run or choose a new v0.46 directory.")
        saved=data["suite"]!=VERSION
        if mode not in ("audit","report","diagnose") and saved!=fresh:
            raise ValueError("Different benchmark suite. Choose a separate folder.")
        fresh=saved
        rows=data["projects"]
        if not isinstance(rows,dict) or not set(rows)<=(fresh45.CASES if fresh else CASES).keys():
            raise ValueError("Invalid suite projects")
    else:
        if mode in ("report","audit","diagnose") or args.bench_check:raise ValueError("No saved benchmark report")
        if root.exists() and any(root.iterdir()):raise ValueError("Choose an empty suite directory")
        rows={}
    cases=fresh45.CASES if fresh else CASES
    if fresh and getattr(args,"bench_recover",False):raise ValueError("Recovery disabled for clean evaluations")
    if mode=="diagnose":
        from .evidence48 import diagnose
        return diagnose(root,rows,contract,snapshot)
    if mode=="audit":
        from .release44 import audit
        return audit(root,rows,confirm)
    if mode=="report":
        for name,row in rows.items():
            if name not in cases:raise ValueError("Unknown benchmark project")
            folder=root/name
            if folder.is_symlink() or not folder.is_dir() or trials.stamp(snapshot(folder))!=row.get("stamp"):
                row.update(state="stale",unchanged=False)
        return report(root,rows)
    if getattr(args,"bench_recover",False):
        print("Offline recovery • verify contract, fixture or README repairs. Code executes unsandboxed.")
        if not confirm("Recover "+mode+" in "+str(root)+"?"):return
    elif not args.bench_check:
        print("Benchmark •",root,"• approvals",args.approvals or "shell")
        print("Tasks and excerpts may go to enabled providers. Commands run unsandboxed.")
        print("Up to 40 inference attempts per project. Stop after 60,000 reported tokens. Billing unverified.")
        if not confirm("Start or resume benchmark • "+mode+"?"):return
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    args.cooldowns41={}
    args.remaining41=getattr(args,"bench_wait",0)
    args.stop41=False
    order=sorted(cases,key=lambda n:rows.get(n,{}).get("state")!="paused") if mode in ("all","fresh") else [mode]
    for name in order:
        execute(root,name,rows,args,Agent,confirm)
        if args.stop41:break
        if not args.bench_check and rows.get(name,{}).get("state")=="unavailable":break
    report(root,rows)
