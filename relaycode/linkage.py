"""Conservative cross-module call checks for flat Python projects."""
import ast
import inspect
from .contracts import signature

def constructor(cls):
    if cls.bases or cls.keywords: return None
    methods={n.name:n for n in cls.body if isinstance(n,ast.FunctionDef)}
    if "__new__" in methods: return None
    if "__init__" in methods:
        fn=methods["__init__"]
        if fn.decorator_list: return None
        sig=signature(fn)
        params=list(sig.parameters.values())
        if not params or params[0].name!="self": return None
        return sig.replace(parameters=params[1:])
    if len(cls.decorator_list)!=1: return None
    dec=cls.decorator_list[0]
    kw=False
    if isinstance(dec,ast.Call):
        for a in dec.keywords:
            if a.arg not in ("slots","frozen","repr","eq","order","kw_only"): return None
            if a.arg=="kw_only": kw=ast.literal_eval(a.value)
        dec=dec.func
    if ast.unparse(dec).split(".")[-1]!="dataclass": return None
    P=inspect.Parameter
    params=[]
    for n in cls.body:
        if not isinstance(n,ast.AnnAssign): continue
        if not isinstance(n.target,ast.Name) or isinstance(n.value,ast.Call): return None
        if any(x in ast.unparse(n.annotation) for x in ("ClassVar","KW_ONLY","InitVar")): return None
        params.append(P(n.target.id,P.KEYWORD_ONLY if kw else P.POSITIONAL_OR_KEYWORD,
                        default=P.empty if n.value is None else None))
    return inspect.Signature(params)

def replace(text,edits):
    lines=text.encode().splitlines(True)
    spans=[]
    for node,new in edits:
        a=sum(map(len,lines[:node.lineno-1]))+node.col_offset
        b=sum(map(len,lines[:node.end_lineno-1]))+node.end_col_offset
        spans.append((a,b,new.encode()))
    raw=text.encode()
    last=len(raw)
    for a,b,value in sorted(spans,reverse=True):
        if b>last: return text
        raw=raw[:a]+value+raw[b:]
        last=a
    result=raw.decode()
    ast.parse(result)
    return result

def inspect_files(files):
    trees={f[:-3]:ast.parse(s) for f,s in files.items() if f.endswith(".py") and "/" not in f}
    defs={}
    refs={}
    for mod,tree in trees.items():
        names=refs[mod]={}
        for n in tree.body:
            if isinstance(n,(ast.FunctionDef,ast.ClassDef)):
                defs[mod,n.name]=n
                names[n.name]=(mod,n.name)
            if isinstance(n,ast.ImportFrom):
                for a in n.names: names[a.asname or a.name]=(n.module,a.name)
            if isinstance(n,ast.Import):
                for a in n.names: names[a.asname or a.name]=(a.name,None)
        for n in ast.walk(tree):
            if isinstance(n,ast.arg): names.pop(n.arg,None)
            if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store): names.pop(n.id,None)

    def resolve(mod,node):
        if isinstance(node,ast.Name): return refs[mod].get(node.id)
        if isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name):
            dep=refs[mod].get(node.value.id)
            if dep and dep[1] is None: return dep[0],node.attr

    issues=set()
    changes={}
    for mod,tree in trees.items():
        f=mod+".py"
        edits=[]
        for n in ast.walk(tree):
            if isinstance(n,ast.Call):
                ref=resolve(mod,n.func)
                obj=defs.get(ref)
                if not obj or ref[0]==mod: continue
                if any(isinstance(a,ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords): continue
                cls=isinstance(obj,ast.ClassDef)
                if not cls and obj.decorator_list: continue
                try: sig=constructor(obj) if cls else signature(obj)
                except (ValueError,TypeError): continue
                if sig is None: continue
                try: sig.bind(*n.args,**{a.arg:a.value for a in n.keywords})
                except TypeError as exc:
                    what="constructor" if cls else "function"
                    issues.add(f"{f} line {n.lineno} • {what} {ref[0]}.{obj.name}{sig} • supplied keywords {[k.arg for k in n.keywords]} • {exc}")
                    if not cls or n.args or not sig.parameters: continue
                    from .architecture import documented_fields
                    mapped=documented_fields(obj,sig,n.keywords)
                    if mapped:
                        edits.append((n,ast.unparse(ast.Call(func=n.func,args=[],keywords=mapped))))
                        continue
                    kept=[k for k in n.keywords if k.arg in sig.parameters]
                    extras=[k for k in n.keywords if k.arg not in sig.parameters]
                    if not extras or not all(isinstance(k.value,(ast.Constant,ast.Name)) for k in extras): continue
                    if set(sig.parameters)!={k.arg for k in kept}: continue
                    edits.append((n,ast.unparse(ast.Call(func=n.func,args=[],keywords=kept))))
            if not (isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Tuple)
                    and isinstance(n.value,ast.Call)): continue
            ref=resolve(mod,n.value.func)
            fn=defs.get(ref)
            if not isinstance(fn,ast.FunctionDef) or ref[0]==mod or fn.decorator_list: continue
            returns=[r.value for r in ast.walk(fn) if isinstance(r,ast.Return)]
            if not returns or not all(isinstance(r,ast.Call) for r in returns): continue
            types={resolve(ref[0],r.func) for r in returns}
            if len(types)!=1: continue
            kind=next(iter(types))
            cls=defs.get(kind)
            if not isinstance(cls,ast.ClassDef) or cls.bases or not any("dataclass" in ast.unparse(d) for d in cls.decorator_list): continue
            if any(getattr(m,"name","") in ("__iter__","__getitem__") for m in cls.body): continue
            fields={m.target.id for m in cls.body if isinstance(m,ast.AnnAssign) and isinstance(m.target,ast.Name)}
            issues.add(f"{f} line {n.lineno} • {ref[0]}.{fn.name} returns {cls.name} with fields {sorted(fields)}, cannot unpack")
            targets=n.targets[0].elts
            if not all(isinstance(x,ast.Name) and x.id in fields for x in targets): continue
            if any(isinstance(x,ast.Name) and x.id=="_relay_result" for x in ast.walk(tree)): continue
            prefix=files[f].splitlines()[n.lineno-1][:n.col_offset]
            if prefix.strip(): continue
            assignments=["_relay_result = "+ast.unparse(n.value)]
            assignments.extend(x.id+" = _relay_result."+x.id for x in targets)
            edits.append((n,("\n"+prefix).join(assignments)))
        if edits:
            updated=replace(files[f],edits)
            if updated!=files[f]: changes[f]=updated
    return issues,changes
