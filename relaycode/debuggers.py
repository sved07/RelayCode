"""Optional parallel diagnosis. Only the coordinator edits files and runs tests."""
from concurrent.futures import ThreadPoolExecutor
from .router import Router
from .quality import decode_object

def proposals(team,prompt,payload,single=False):
    from .swarm import messages
    limit=team.s.get("debug_limit",6)
    left=limit-getattr(team,"diagnoses",0)
    if left<=0:
        raise ValueError("Diagnosis budget reached. /resume starts a fresh diagnosis budget.")
    providers=list(dict.fromkeys(p for p,m in team.r.ordered("code") if not team.r.wait(p,m)))
    if not providers:
        waits=[team.r.wait(p,m) for p,m in team.r.routes if (p,m) not in vars(team.r).get("pending",())]
        delay=min(waits) if waits else 0
        raise ValueError("All routes cooling down. Earliest retry in "+str(delay)+" seconds." if delay else "No eligible debugger route. Use /refresh.")
    width=min(left,1 if single else team.s.get("debug_width",1),len(providers))
    team.diagnoses=getattr(team,"diagnoses",0)+max(1,width)
    team.g["diagnoses"]=team.g.get("diagnoses",0)+max(1,width)
    team.save("running")
    if width<2:
        return [team.r.ask("code",messages(prompt,payload),agent=False)]
    workers=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for provider,focus in zip(providers,("Trace the failing implementation.","Check caller and callee contracts first.")):
            r=team.r.child()
            r.budget=getattr(team.r,"budget",None)
            r.stream=False
            r.parallel_debugger=True
            r.routes=[route for route in team.r.routes if route[0]==provider]
            r.task=team.r.task
            r.preferred=team.r.preferred.copy()
            workers.append((r,pool.submit(r.ask,"code",messages(prompt+" "+focus,payload),agent=False)))
        replies=[]
        for r,future in workers:
            replies.append(future.result())
            team.r.requests+=r.requests
            team.r.tokens+=r.tokens
            team.r.measured+=r.measured
    return replies

def decode(reply):
    plan=decode_object(reply)
    if not isinstance(plan,dict) or not isinstance(plan.get("reason"),str) or not isinstance(plan.get("edits"),list):
        raise ValueError("Expected reason and edits")
    if not all(isinstance(e,dict) and all(isinstance(e.get(k),str) for k in ("path","new")) and isinstance(e.get("old",""),str) and ("old" in e or "symbol" in e or "id" in e) for e in plan["edits"]):
        raise ValueError("Invalid edit schema")
    return plan
