"""Check planned exports and infer ownership only with supporting evidence."""
import ast
import re
import json
from . import linkage
from .quality import test_file

def plan(graph,examples):
    for f,j in graph.items():
        names=j.get("exports",[])
        if not isinstance(names,list) or any(not isinstance(x,str) or not x.isidentifier() for x in names):
            raise ValueError("Use a list of public names for exports in "+f)
        if len(set(names))!=len(names): raise ValueError("Duplicate API in "+f)
        for dep,names in j.get("requires",{}).items():
            if dep not in j["needs"] or not isinstance(names,list) or any(not isinstance(x,str) or x not in graph[dep].get("exports",[]) for x in names):
                raise ValueError(f"{f} requires an undeclared API from {dep}. Revise the plan.")
    for row in examples:
        j=graph[row["file"]]
        if j.get("exports") and row["function"] not in j["exports"]:
            raise ValueError("Example outside declared API • "+row["function"])

def gaps(jobs,files):
    issues=set()
    for f,text in files.items():
        if test_file(f): continue
        tree=ast.parse(text)
        names={getattr(n,"name",None):n for n in tree.body}
        for name in jobs[f].get("exports",[]):
            node=names.get(name)
            if not isinstance(node,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)):
                issues.add(f"{f} missing declared API {name}")
            elif all(isinstance(n,ast.Pass) or isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant)
                     or isinstance(n,ast.Raise) and ast.unparse(n.exc).startswith("NotImplementedError") for n in node.body):
                issues.add(f"{f} contains stub {name}")
    return issues

def inventory(team,files):
    path=team.p.path("contract.json")
    if not path.exists(): return []
    try: modules=json.loads(path.read_text()).get("modules",{})
    except (ValueError,AttributeError): return ["Cannot read contract.json"]
    if not isinstance(modules,dict): return []
    notes=[]
    for f,text in files.items():
        rows=modules.get(f[:-3],modules.get(f))
        if not isinstance(rows,list): continue
        declared={r["name"] for r in rows if isinstance(r,dict) and isinstance(r.get("name"),str)}
        actual={n.name for n in ast.parse(text).body if isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and not n.name.startswith("_")}
        for name in sorted(declared-actual): notes.append(f+" missing contract API "+name)
        if actual-declared: notes.append(f+" absent from contract.json • "+", ".join(sorted(actual-declared)))
    return notes

def additions(issues,files,jobs):
    result={}
    for msg in issues:
        match=re.search(r"(?:imports|calls) missing (\w+)\.(\w+)",msg)
        if match: f,name=match[1]+".py",match[2]
        else:
            match=re.match(r"(\w+\.py) missing declared API (\w+)",msg)
            if not match: continue
            f,name=match.groups()
        if f not in files or name.startswith("_"): continue
        tables=re.findall(r'(?i)CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\["\x60]?(\w+)',files[f])
        if name in jobs[f].get("exports",[]) or any(name.endswith("_"+t) for t in tables):
            result.setdefault(f,set()).add(name)
    return result

def append_api(text,raw,names):
    tree=ast.parse(raw)
    seen=set()
    for node in tree.body:
        if not isinstance(node,ast.FunctionDef) or node.name not in names or node.name in seen or node.decorator_list:
            raise ValueError("Return only requested missing functions")
        seen.add(node.name)
    if not seen: raise ValueError("Missing function definition")
    return text.rstrip()+"\n\n\n"+raw.strip()+"\n"

def forward(files,issues):
    """Thread one optional keyword through a wrapper to a matching callee."""
    out={}
    for msg in sorted(issues):
        m=re.search(r"function (\w+)\.(\w+)\(.*unexpected keyword argument '([a-zA-Z_]\w*)'",msg)
        if not m: continue
        f,name,kw=m[1]+".py",m[2],m[3]
        if f not in files or f in out: continue
        tree=ast.parse(files[f])
        funcs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
        fn=funcs.get(name)
        if not fn or fn.decorator_list or not fn.args.kwonlyargs or fn.args.kwarg: continue
        if any(n.arg==kw for n in fn.args.kwonlyargs+fn.args.args) or any(isinstance(n,ast.Name) and n.id==kw for n in ast.walk(fn)): continue
        calls=[]
        for n in ast.walk(fn):
            if not isinstance(n,ast.Call) or not isinstance(n.func,ast.Name) or n.func.id not in funcs: continue
            dest=funcs[n.func.id]
            if kw in [a.arg for a in dest.args.kwonlyargs] and n.keywords and all(k.arg and k.arg!=kw for k in n.keywords):
                calls.append(n)
        if len(calls)!=1: continue
        call=calls[0]
        fn.args.kwonlyargs.append(ast.arg(arg=kw))
        fn.args.kw_defaults.append(ast.Constant(value=None))
        call.keywords.append(ast.keyword(arg=kw,value=ast.Name(id=kw,ctx=ast.Load())))
        out[f]=linkage.replace(files[f],[(fn,ast.unparse(fn))])
    return out

def documented_fields(cls,sig,keywords):
    """Map prefixed totals only when the class documents the derived expression."""
    doc=ast.get_docstring(cls) or ""
    result={}
    for key in sig.parameters:
        hits=[k for k in keywords if k.arg==key or k.arg.endswith("_"+key)]
        if len(hits)==1: result[key]=hits[0]
    remaining=set(sig.parameters)-result.keys()
    if len(remaining)!=1 or len(result)<2: return None
    field=next(iter(remaining))
    if not re.search(r"(?m)^\s*"+re.escape(field)+r"\s*:",doc): return None
    section=re.split(r"(?m)^\s*"+re.escape(field)+r"\s*:",doc)[-1]
    for k in keywords:
        v=k.value
        if not isinstance(v,ast.BinOp) or not isinstance(v.op,(ast.Sub,ast.Add)): continue
        matches=[next((key for key,item in result.items() if ast.dump(item.value)==ast.dump(expr)),None) for expr in (v.left,v.right)]
        if None in matches: continue
        op="-" if isinstance(v.op,ast.Sub) else "+"
        if re.search(r"\b"+matches[0]+r"\s*"+re.escape(op)+r"\s*"+matches[1]+r"\b",section):
            result[field]=k
            if all(x in result.values() or isinstance(x.value,(ast.Constant,ast.Name)) for x in keywords):
                return [ast.keyword(arg=key,value=result[key].value) for key in sig.parameters]
    return None
