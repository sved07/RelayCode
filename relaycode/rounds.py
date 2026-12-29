"""Per-swarm trial accounting. Preserve the aggregate counter for old sessions."""
def used(g,local):
    n=g.get("local_attempt",0)
    return n if local else max(0,g.get("attempt",0)-n)

def limit(s,local):
    if local:
        return s.get("local_limit",12 if s.get("repair_limit",3) else 0)
    return s.get("repair_limit",3)

def available(team,local):
    return used(team.g,local)<limit(team.s,local)

def require(team,local):
    if not available(team,local):
        kind="local" if local else "model"
        raise ValueError(f"Repair budget exhausted ({kind}). Raise the limit with /swarm repairs {kind} +5 then /resume.")

def charge(g,local):
    g["attempt"]=g.get("attempt",0)+1
    if local: g["local_attempt"]=g.get("local_attempt",0)+1

def status(team):
    return "Repairs   "+"   ·   ".join(f"{label} {used(team.g,k)}/{limit(team.s,k)}" for k,label in [(True,"local"),(False,"model")])

def configure(team,arg):
    fields=arg.split()[1:]
    if not fields: return status(team)
    kind="model" if len(fields)==1 else fields[0]
    if len(fields)>2 or kind not in ("local","model"):
        raise ValueError("Use /swarm repairs [local|model] N or +N")
    local=kind=="local"
    value=fields[-1]
    if not value.removeprefix("+").isdecimal(): raise ValueError("Use a nonnegative number or +N")
    n=int(value)
    if value.startswith("+"):
        n+=max(limit(team.s,local),used(team.g,local))
    if n>1000000: raise ValueError("Choose a total up to 1000000")
    if len(fields)==1 and n==0:
        team.s["local_limit"]=0
    elif not local and n and len(fields)==1 and not team.s.get("repair_limit",3) and not team.s.get("local_limit"):
        team.s["local_limit"]=12
    elif not local:
        team.s.setdefault("local_limit",limit(team.s,True))
    team.s["local_limit" if local else "repair_limit"]=n
    team.p.save()
    return status(team)
