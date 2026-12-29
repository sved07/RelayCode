"""Plain-source debugger. The coordinator owns file selection and writes."""
import ast
import re
from . import focused,patches
from .project import clean

def extract(reply):
    if not isinstance(reply,str): raise ValueError("Expected Python source")
    text=reply.strip()
    blocks=re.findall(r"(?ms)^\s*```(?:python3?|py)?[ \t]*\n(.*?)^\s*```[ \t]*$",text)
    if blocks:
        if len(blocks)!=1 or text.count("```")!=2: raise ValueError("Return a single Python code block")
        text=blocks[0].strip()
    if not text or clean(text)!=text:
        raise ValueError("Missing or redacted source")
    return text

def parse(reply,name,raw):
    text=extract(reply)
    tree=ast.parse(text)
    # Complete replacement for a file that contains declarations or imports.
    # A standalone function may also be returned for a large module.
    if set(focused.public(raw))<=set(focused.public(text)) and (len(tree.body)>1 or len(ast.parse(raw).body)==1):
        return focused.validate(raw,text+"\n")
    visible,meta=patches.window(raw,1)
    if len(raw.encode())<=12000:
        # The model was sent the whole file, so all definitions are eligible.
        meta["symbols"]={k:None for k in patches.symbols(raw)}
        visible=raw
    return focused.parse(text,name,raw,visible,meta,whole=True)

def target(files,log,candidates):
    # The failing test names its primary module even when stderr contains only
    # a subprocess failure. Prefer the deepest implementation traceback otherwise.
    primary=re.search(r"\btest_([A-Za-z_]\w*)\.",log)
    locations=re.findall(r'File "([^"]+\.py)", line \d+',log)
    locations=[re.split(r"[/\\]",x)[-1] for x in locations]
    for name in reversed(locations):
        found=[f for f in candidates if f.endswith("/"+name) or f==name]
        if len(found)==1: return found[0]
    from . import httpcheck
    preferred=httpcheck.rank({f:files[f] for f in candidates},log)
    if preferred:return preferred[0]
    if primary and primary[1]+".py" in candidates: return primary[1]+".py"
    return next(iter(candidates))
