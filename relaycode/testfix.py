"""Traceback-driven repairs for test harnesses and standalone imports."""
import ast
import re
from pathlib import Path
from .linkage import replace

def imports(raw,files):
    changes=[]
    for n in ast.walk(ast.parse(raw)):
        if not isinstance(n,ast.ImportFrom) or n.level!=1: continue
        if n.module and n.module+".py" in files:
            updated=ast.ImportFrom(module=n.module,names=n.names,level=0)
        elif not n.module and all(a.name+".py" in files for a in n.names):
            updated=ast.Import(names=n.names)
        else: continue
        changes.append((n,ast.unparse(updated)))
    return replace(raw,changes) if changes else raw

def local(files,log):
    fixes={}
    for f,raw in files.items():
        if "/" in f or not f.endswith(".py") or f not in log: continue
        text=raw
        if "__init__.py" not in files and "attempted relative import with no known parent package" in log:
            text=imports(text,files)
        if f.startswith("test_") and "No module named" in log and "subprocess" in text and "cwd=" in text:
            tree=ast.parse(text)
            # Only rewrite a literal Python module launcher when the reported missing
            # module is a planned sibling script. Keep cwd, environment and assertions.
            edits=[]
            for node in ast.walk(tree):
                if not isinstance(node,ast.List) or len(node.elts)<3: continue
                a,b,c=node.elts[:3]
                if (ast.unparse(a)!="sys.executable" or not isinstance(b,ast.Constant) or b.value!="-m"
                     or not isinstance(c,ast.Constant) or not isinstance(c.value,str)): continue
                mod=c.value
                if not mod.isidentifier() or mod+".py" not in files or not re.search(r"No module named ['\"]?"+re.escape(mod)+r"\b",log): continue
                replacement=ast.List(elts=[a,ast.parse(f"str(__import__('pathlib').Path(__file__).resolve().with_name({mod+'.py'!r}))",mode="eval").body,*node.elts[3:]],ctx=ast.Load())
                edits.append((node,ast.unparse(replacement)))
            if edits: text=replace(text,edits)
        if text!=raw: fixes[f]=text
    return fixes

def warnings(files,task,rules):
    """Flag candidate test assumptions for review, without changing assertions."""
    contract=(task+" "+str(rules)).lower()
    notes=[]
    for f,text in files.items():
        if not f.startswith("test_"): continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node,ast.FunctionDef) or not node.name.startswith("test"): continue
            if "hashable" in node.name and "hashable" not in contract and "hashability" not in contract:
                notes.append(f+" • "+node.name+" assumes hashability. Check the task.")
            for call in ast.walk(node):
                if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr in ("assertIn","assertRegex","assertRaisesRegex"):
                    if call.args and isinstance(call.args[0],ast.Constant) and isinstance(call.args[0].value,str):
                        value=call.args[0].value
                        if "exception" in ast.unparse(call) or "stderr" in ast.unparse(call):
                            if value.lower() not in contract:
                                notes.append(f+" • "+node.name+" asserts unspecified diagnostic wording: "+value[:100])
    return notes

def preview(team,name):
    """Run one generated suite after its implementation has been staged."""
    from . import trials
    from .project import clean
    files=trials.capture(team.p)
    stamp=trials.stamp(files)
    g=team.g
    if g.get("test_previews",{}).get(name,{}).get("stamp")==stamp: return
    result=trials.run(team,files,"Early check "+name,targets=[Path(name).stem])
    g.setdefault("test_previews",{})[name]=dict(stamp=stamp,count=result["count"],errors=len(result["errors"]))
    team.save("running","Early test check • "+name)
