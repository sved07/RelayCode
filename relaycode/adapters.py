"""Conservative local export adapters. Never import a draft for inspection."""
import ast
from .contracts import signature

def methods(tree):
    result={}
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef) or cls.name.startswith("_"): continue
        for fn in cls.body:
            if not isinstance(fn,ast.FunctionDef): continue
            decorators=[ast.unparse(d) for d in fn.decorator_list]
            if decorators not in ([],["classmethod"],["staticmethod"]): continue
            if all(isinstance(n,ast.Pass) or isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant)
                   or isinstance(n,ast.Raise) for n in fn.body): continue
            kind=decorators[0] if decorators else "instance"
            try:
                signature(fn).bind(*([] if kind=="staticmethod" else [None]))
            except TypeError: continue
            result.setdefault(fn.name,[]).append((cls.name,kind))
    return result

def serializer(text):
    tree=ast.parse(text)
    for node in tree.body:
        if getattr(node,"name",None)=="to_dict": return None
        if isinstance(node,(ast.Import,ast.ImportFrom)) and any((a.asname or a.name) in ("to_dict","*") for a in node.names): return None
        if isinstance(node,(ast.Assign,ast.AnnAssign)) and any(isinstance(n,ast.Name) and n.id=="to_dict" for n in ast.walk(node)): return None
    bound=methods(tree).get("to_dict",[])
    classes=[n for n in tree.body if isinstance(n,ast.ClassDef) and not n.name.startswith("_")]
    records=[cls.name for cls in classes if any(ast.unparse(d.func if isinstance(d,ast.Call) else d) in
             ("dataclass","dataclasses.dataclass") for d in cls.decorator_list)]
    if not (bound or records): return None
    lines=["def to_dict(obj):",'    """Serialize a model, respecting its own conversion method."""']
    if bound:
        owners=", ".join(name for name,_ in bound)
        lines+=["    if isinstance(obj, ("+owners+",)):", "        return obj.to_dict()"]
    if records:
        lines+=["    from dataclasses import asdict","    from datetime import date, time","    from enum import Enum",
                "    def convert(value):","        if isinstance(value, (date, time)): return value.isoformat()",
                "        if isinstance(value, Enum): return convert(value.value)",
                "        if isinstance(value, dict): return {k: convert(v) for k, v in value.items()}",
                "        if isinstance(value, (list, tuple)): return [convert(v) for v in value]",
                "        return value","    if isinstance(obj, ("+", ".join(records)+",)):","        return convert(asdict(obj))"]
    lines+=["    raise TypeError('Expected a supported model instance')"]
    return text.rstrip()+"\n\n\n"+"\n".join(lines)+"\n"

def local(jobs,files,problems):
    out={}
    for path,text in files.items():
        if path+" missing declared API to_dict" not in problems: continue
        if "to_dict" not in jobs[path].get("exports",[]): continue
        updated=serializer(text)
        if updated: out[path]=updated
    return out

def additions(text,reply,names):
    """Extract requested definitions only, keeping existing classes untouched."""
    import textwrap
    from .architecture import append_api
    from .focused import block
    source=textwrap.dedent(block(reply))
    tree=ast.parse(source)
    original=ast.parse(text)
    have={ast.dump(n) for n in original.body}
    found={}
    for n in tree.body:
        if ast.dump(n) in have: continue
        if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str): continue
        if not isinstance(n,(ast.FunctionDef,ast.ClassDef)) or n.name not in names or n.name in found:
            raise ValueError("Return just the missing definitions or preserve existing definitions exactly")
        if isinstance(n,ast.FunctionDef) and n.args.args and n.args.args[0].arg in ("self","cls"):
            raise ValueError("An instance method cannot be exported as a standalone function")
        if n.decorator_list: raise ValueError("Omit decorators from new exports")
        found[n.name]=ast.unparse(n)
    if set(found)!=set(names): raise ValueError("Missing requested definitions")
    raw="\n\n".join(found.values())
    if any(isinstance(n,ast.ClassDef) and n.name in found for n in tree.body):
        return text.rstrip()+"\n\n\n"+raw+"\n"
    return append_api(text,raw,names)

def describe(team,path):
    from . import architecture,ui
    g=team.g
    job=g.get("jobs",{}).get(path)
    if not job or not path.endswith(".py"):
        raise ValueError("Choose a planned Python filename")
    text=job.get("draft")
    origin="saved draft"
    if text is None and "done" in job:
        text=team.p.path(path).read_text()
        origin="project file"
    if text is None:
        ui.note("Pending • "+path)
        return
    ui.note(path+" • "+origin+" • local inspection")
    tree=ast.parse(text)
    for node in tree.body:
        if isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
            ui.note("  "+node.name+(" (class)" if isinstance(node,ast.ClassDef) else " (function)"))
    for name,owners in methods(tree).items():
        for cls,kind in owners:
            ui.note(f"  {cls}.{name} ({kind}, no required arguments after binding)")
    issues=architecture.gaps(g["jobs"],{path:text})
    for issue in sorted(issues): ui.note(issue)
    if local(g["jobs"],{path:text},issues):
        ui.note("Local to_dict adapter available. /resume will validate the draft.")
