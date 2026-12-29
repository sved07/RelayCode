"""Recognize a narrow HTTP request shape without relaxing general path checks."""
import re
import json
from .project import clean

VERBS={"GET","POST","HEAD","PUT","PATCH","DELETE","OPTIONS"}
HANDLERS={"handle_request","handle_http_request","dispatch_request","route_request","dispatch_http"}
FIELDS={"path","route","endpoint","request_path","url_path","target","uri"}
ROOTS=set("bin boot dev etc home lib lib64 media mnt opt proc root run sbin srv sys tmp usr var private volumes system applications library windows programdata".split())

def verb(x):
    return isinstance(x,str) and x in VERBS

def slot(row):
    if row.get("function") not in HANDLERS:
        return None
    args=row["args"]
    hits=[]
    for i,item in enumerate(args):
        if isinstance(item,dict) and verb(item.get("method")):
            hits.extend((i,k) for k in item if k in FIELDS)
        elif verb(item) and i+1<len(args) and isinstance(args[i+1],str) and args[i+1].startswith("/"):
            hits.append((i+1,None))
    return hits[0] if len(hits)==1 else None

def validate(route):
    if not isinstance(route,str) or len(route)>1024 or not re.fullmatch(
            r"/(?:[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*/?)?(?:\?[a-zA-Z0-9_=&+~-]+)?",route):
        raise ValueError("Unsupported HTTP route syntax")
    if route.partition("?")[0].split("/")[1].lower() in ROOTS:
        raise ValueError("Reserved filesystem prefix in HTTP route")
    return route

def prepare(team,preview=False):
    from .scheduler import examples
    g=team.g
    rows=[]
    blocked=list(g.get("held_examples",[]))
    for row in g.get("examples",[]):
        try:
            rows.extend(examples([row],g["jobs"]))
        except ValueError as exc:
            blocked.append(dict(row=row,reason=clean(str(exc))[:150]))
    g.update(examples=rows,held_examples=blocked)
    if blocked:
        print(f"{len(blocked)} examples held for review. /swarm examples • completion blocked until corrected.")
    if preview: team.p.save()
    else: team.save("running")

def edit(team,arg):
    from . import scheduler,coordination,architecture
    g=team.g
    if g.get("state")=="paused" and g.get("jobs"):
        prepare(team,preview=True)
    held=g.get("held_examples",[])
    if arg=="examples":
        print(len(g.get("examples",[])),"active •",len(held),"held")
        for n,item in enumerate(g.get("examples",[]),1):
            print("Active",n,clean(item["file"]),clean(item["function"]),clean(json.dumps(item["args"])))
            if "expect" in item:
                print("Match •",item.get("match","exact"),clean(json.dumps(item["expect"])),clean(json.dumps(item.get("extra_fields",{}))) if item.get("extra_fields") else "")
            if item.get("setup"): print("Setup •",clean(json.dumps(item["setup"])))
        for i,item in enumerate(held,1):
            print(i,clean(item["row"]["function"]),item["reason"],clean(json.dumps(item["row"]["args"])))
        if held: print('Correct with /swarm example N JSON_ARRAY • only arguments can change')
        return
    if g.get("state")!="paused":
        raise ValueError("Pause the swarm before editing examples")
    parts=arg.split(maxsplit=2)
    if len(parts)!=3 or not parts[1].isdigit() or not 1<=int(parts[1])<=len(held):
        raise ValueError("Use /swarm examples to list held IDs")
    index=int(parts[1])-1
    args=json.loads(parts[2])
    if not isinstance(args,list): raise ValueError("Supply a JSON array")
    row=dict(held[index]["row"],args=args)
    rows=scheduler.examples(g["examples"]+[row],g["jobs"])
    coordination.rules(dict(rules=g.get("rules",{}),examples=rows),g["jobs"])
    architecture.plan(g["jobs"],rows)
    g["examples"]=rows
    held.pop(index)
    for key in ("checked_stamp","audit","independent"): g.pop(key,None)
    team.p.save()
    print("Updated arguments. Expected outcome unchanged. Use /resume.")
