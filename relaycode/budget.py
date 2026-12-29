"""Bound optional swarm context without cropping the user's task or source anchors."""
import json

def fit(messages,provider,retry=False):
    if len(messages)!=2:
        return messages
    try:
        data=json.loads(messages[-1]["content"])
    except (TypeError,ValueError,KeyError):
        return messages
    if not isinstance(data,dict) or not any(k in data for k in ("dependencies","failure","requirements","notes")):
        return messages
    limit={"groq":13500,"openrouter":18000,"hf":15000}.get(provider,15000)
    if retry:
        limit=min(limit//2,max(1000,len(messages[-1]["content"])//2))
    def encode():
        return json.dumps(data,ensure_ascii=False,separators=(",",":"))
    def crowded():
        return len(encode().encode())+len(messages[0]["content"].encode())>limit
    for key in ("skills","interfaces","prior_decisions","notes","mismatches","project_files"):
        if crowded():
            data.pop(key,None)
    if crowded() and isinstance(data.get("dependencies"),dict):
        deps=data["dependencies"]
        optional=deps.pop("tested_interfaces",{})
        if optional and not crowded():
            deps["tested_interfaces"]={k:str(v)[:250] for k,v in optional.items()}
        for n in (800,400,180):
            if crowded():
                for k,v in list(deps.items()):
                    if isinstance(v,str) and len(v)>n:
                        deps[k]=v[:n]+"…"
    if crowded() and isinstance(data.get("files"),dict):
        files=data["files"]
        if "failure" in data:
            # Preserve complete windows, ID maps and exact snippets together.
            while len(files)>1 and crowded():
                name=next(reversed(files))
                for k in ("files","locations","numbered"):
                    data.get(k,{}).pop(name,None)
        elif "requirements" in data:
            for n in (900,450,200):
                if crowded():
                    for k,v in files.items():
                        files[k]=v[:n]
    return [messages[0],dict(messages[-1],content=encode())]
