"""Machine-readable Python interface inventory. Never import the user's modules here."""
import ast
import inspect
from pathlib import Path

def signature(node):
    P=inspect.Parameter
    args=node.args
    params=[]
    pos=args.posonlyargs+args.args
    for i,a in enumerate(pos):
        kind=P.POSITIONAL_ONLY if i<len(args.posonlyargs) else P.POSITIONAL_OR_KEYWORD
        params.append(P(a.arg,kind,default=None if i>=len(pos)-len(args.defaults) else P.empty))
    if args.vararg:
        params.append(P(args.vararg.arg,P.VAR_POSITIONAL))
    for a,d in zip(args.kwonlyargs,args.kw_defaults):
        params.append(P(a.arg,P.KEYWORD_ONLY,default=P.empty if d is None else None))
    if args.kwarg:
        params.append(P(args.kwarg.arg,P.VAR_KEYWORD))
    return inspect.Signature(params)

def describe(raw):
    tree=ast.parse(raw)
    result={}
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            result[node.name]=(ast.unparse(node.args)+(" -> "+ast.unparse(node.returns) if node.returns else ""))[:350]
        if isinstance(node,ast.ClassDef):
            result[node.name]={m.name:ast.unparse(m.args)[:250] for m in node.body if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))}
            result[node.name]["fields"]=[ast.unparse(m.target) for m in node.body if isinstance(m,ast.AnnAssign)]
    return result

def violations(files):
    trees={}
    for f,raw in files.items():
        if "/" not in f and f.endswith(".py"):
            try:
                trees[Path(f).stem]=ast.parse(raw)
            except (SyntaxError,ValueError):
                continue
    problems=set()
    for mod,tree in trees.items():
        bindings={}
        modules={}
        shadowed={n.arg for n in ast.walk(tree) if isinstance(n,ast.arg)}
        shadowed.update(n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store))
        for n in tree.body:
            if isinstance(n,ast.Import):
                for a in n.names:
                    alias=a.asname or a.name
                    if a.name in trees and alias not in shadowed:
                        modules[alias]=a.name
        for n in tree.body:
            if not isinstance(n,ast.ImportFrom) or n.module not in trees:
                continue
            body=trees[n.module].body
            names={x.name:x for x in body if hasattr(x,"name")}
            dynamic=any(isinstance(x,(ast.If,ast.Try)) for x in body) or "__getattr__" in names
            for x in body:
                if isinstance(x,(ast.Import,ast.ImportFrom)):
                    for a in x.names:
                        names[a.asname or a.name]=x
                        dynamic|=a.name=="*"
                if isinstance(x,(ast.Assign,ast.AnnAssign)):
                    for y in ast.walk(x):
                        if isinstance(y,ast.Name) and isinstance(y.ctx,ast.Store):
                            names[y.id]=x
            for a in n.names:
                if a.name not in names and a.name!="*" and not dynamic:
                    problems.add(f"{mod}.py imports missing {n.module}.{a.name}")
                obj=names.get(a.name)
                if isinstance(obj,(ast.FunctionDef,ast.AsyncFunctionDef)) and not obj.decorator_list:
                    bindings[a.asname or a.name]=signature(obj)
        for call in ast.walk(tree):
            if not isinstance(call,ast.Call): continue
            fn=call.func
            if isinstance(fn,ast.Attribute) and isinstance(fn.value,ast.Name) and fn.value.id in modules:
                dep=modules[fn.value.id]
                body=trees[dep].body
                if not any(isinstance(x,(ast.If,ast.Try,ast.For,ast.With)) or getattr(x,"name","")=="__getattr__" for x in body):
                    exported={getattr(x,"name","") for x in body}
                    exported.update(a.asname or a.name for x in body if isinstance(x,(ast.Import,ast.ImportFrom)) for a in x.names)
                    exported.update(x.id for x in ast.walk(trees[dep]) if isinstance(x,ast.Name) and isinstance(x.ctx,ast.Store))
                    if fn.attr not in exported and "*" not in exported and not fn.attr.startswith("_"):
                        problems.add(f"{mod}.py calls missing {dep}.{fn.attr} • use an existing API or implement the behavior locally")
            if not isinstance(fn,ast.Name) or fn.id not in bindings:
                continue
            if any(isinstance(a,ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
                continue
            try:
                bindings[call.func.id].bind(*call.args,**{k.arg:k.value for k in call.keywords})
            except TypeError as exc:
                problems.add(f"{mod}.py calls {call.func.id} • {exc}")
    return problems
