"""Resolve edits only against the exact source shown to this debugger."""
import ast
import re
from .project import clean,digest

def symbols(text):
    out={}
    def walk(nodes,prefix=""):
        for n in nodes:
            if isinstance(n,(ast.ClassDef,ast.AsyncFunctionDef,ast.FunctionDef)):
                name=prefix+n.name
                out.setdefault(name,[]).append(n)
                if isinstance(n,ast.ClassDef):
                    walk(n.body,name+".")
    walk(ast.parse(text).body)
    return {name:nodes[0] for name,nodes in out.items() if len(nodes)==1}

def window(text,focus):
    lines=text.splitlines()
    focus=max(1,min(focus,len(lines)))
    defs=symbols(text)
    matches=[n for n in defs.values() if n.lineno<=focus<=n.end_lineno]
    if matches:
        n=min(matches,key=lambda n:n.end_lineno-n.lineno)
        start=max(0,n.lineno-4) if n.end_lineno-n.lineno<85 else max(0,focus-35)
    else:
        start=max(0,focus-24)
    end=min(len(lines),start+100)
    while end>start and len("\n".join(lines[start:end]))>4200:
        if focus-start>end-focus:
            start+=1
        else:
            end-=1
    raw="\n".join(lines[start:end])
    visible=clean(raw)
    meta={"first_line":start+1,"last_line":end,"version":digest(text)[:16],
          "symbols":{name:[n.lineno,n.end_lineno] for name,n in defs.items()
                     if start<n.lineno and n.end_lineno<=end}}
    meta["ids"]={str(i):name for i,name in enumerate(meta["symbols"],1)}
    return visible,meta

def resolve(edit,text,visible,meta):
    new=edit["new"]
    old=edit.get("old","")
    symbol=edit.get("symbol")
    if "id" in edit:
        key=str(edit["id"])
        if symbol is not None or key not in meta.get("ids",{}):
            raise ValueError("Use exactly one listed numeric ID for this file")
        symbol=meta["ids"][key]
    start=edit.get("start")
    end=edit.get("end")
    if edit.get("version",meta["version"])!=meta["version"] or digest(text)[:16]!=meta["version"]:
        raise ValueError("Source version changed")
    lines=text.splitlines(keepends=True)
    if symbol is not None:
        if start is not None or end is not None or not isinstance(symbol,str) or symbol not in meta["symbols"]:
            raise ValueError("Choose one listed symbol")
        node=symbols(text)[symbol]
        start,end=node.lineno,node.end_lineno
        import textwrap
        from .focused import block,named
        replacement=textwrap.dedent(block(new)).strip("\n")
        tree=ast.parse(replacement)
        if len(tree.body)==1 and isinstance(tree.body[0],(ast.FunctionDef,ast.AsyncFunctionDef)) and tree.body[0].decorator_list:
            replacement=named(text,node,replacement)
            tree=ast.parse(replacement)
        if (len(tree.body)!=1 or type(tree.body[0]) is not type(node)
            or tree.body[0].name!=node.name or tree.body[0].decorator_list):
            raise ValueError("Replace exactly the named definition, omitting decorators")
        if hasattr(node,"args") and ast.dump(tree.body[0].args)!=ast.dump(node.args):
            raise ValueError("Preserve the original function signature")
        prefix=lines[start-1][:node.col_offset]
        new=textwrap.indent(replacement,prefix)
    if start is not None or end is not None:
        if type(start)!=int or type(end)!=int or not meta["first_line"]<=start<=end<=meta["last_line"]:
            raise ValueError("Line range outside the shared excerpt")
        source="".join(lines[start-1:end])
        original=source.rstrip("\r\n")
        if original not in visible or clean(original)!=original:
            raise ValueError("Selected lines are redacted or unavailable")
        if symbol is None and (not old or old.rstrip("\r\n")!=original):
            raise ValueError("Copy complete original lines exactly for a range edit")
        updated="".join(lines[:start-1])+new.rstrip("\r\n")+source[len(original):]+"".join(lines[end:])
    else:
        if not old or old not in visible or text.count(old)!=1:
            raise ValueError("Snippet absent or repeated. Use a listed symbol or exact start/end lines.")
        updated=text.replace(old,new,1)
    if updated==text or len(updated.encode())>160000:
        raise ValueError("Empty or oversized change")
    ast.parse(updated)
    return updated
