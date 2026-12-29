"""Propose related Python edits together, before either file is written."""
import ast
import re

from . import contracts, focused, linkage, rounds, sqlschema, trials, ui
from .project import digest


def module(name):
    return (re.fullmatch(r"[A-Za-z_]\w*\.py",name) and not name.startswith("test")
            and not name.endswith("_test.py") and name not in {"setup.py","__main__.py"})


def dependencies(source):
    return {n.module+".py" for n in ast.parse(source).body if isinstance(n,ast.ImportFrom)
            and not n.level and n.module and module(n.module+".py")}


def supply(source,owner,names):
    tree=ast.parse(source)
    bound={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store)}
    bound.update(n.arg for n in ast.walk(tree) if isinstance(n,ast.arg))
    bound.update(n.name for n in tree.body if hasattr(n,"name"))
    bound.update(a.asname or a.name for a in ast.walk(tree) if isinstance(a,ast.alias))
    if names & bound:
        raise ValueError("New helper conflicts with an existing binding")
    imp=next(n for n in tree.body if isinstance(n,ast.ImportFrom) and not n.level and n.module==owner[:-3])
    lines=source.splitlines(True)
    lines.insert(imp.end_lineno,"from "+owner[:-3]+" import "+", ".join(sorted(names))+"\n")
    return "".join(lines)


def lookup(files,caller,owner,checks):
    """Require two failed HTTP expectations and an unscoped text search."""
    if not checks or caller==owner or not module(caller) or not module(owner):
        return {}
    client,service=files[caller],files[owner]
    tree=ast.parse(client)
    imported={a.name for n in tree.body if isinstance(n,ast.ImportFrom) and n.module==owner[:-3]
              and not n.level for a in n.names if not a.asname}
    failures=[r for r,e in zip(checks["plan"]["checks"],checks["results"]) if e and r[0]=="GET"]
    for call in ast.walk(tree):
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id not in imported:
            continue
        match=re.fullmatch(r"search_([a-z_]\w*)s\(str\(\1_id\)\)",ast.unparse(call))
        if not match:continue
        stem=match[1]
        table,key,getter=stem+"s",stem+"_id","get_"+stem
        relevant=[r for r in failures if re.fullmatch("/"+table+r"/[0-9]+",r[1])]
        if not (any(r[3]==200 and len(r)==5 and isinstance(r[4],dict) for r in relevant)
                and any(r[3]==404 for r in relevant)):continue
        if re.search(r"\b"+getter+r"\b",client+"\n"+service):continue
        if not any(isinstance(n,ast.Try) and call in ast.walk(n) and any(
                isinstance(h.type,ast.Name) and h.type.id=="KeyError" and "404" in ast.unparse(h)
                for h in n.handlers) for n in ast.walk(tree)):continue
        if not any(isinstance(n,ast.If) and ast.unparse(n.test)=="method == 'GET'"
                   and any(call in ast.walk(b) for b in n.body) for n in ast.walk(tree)):continue
        schemas=[t[table] for f,src in files.items() if module(f) and table in (t:=sqlschema.describe(src))]
        if len(schemas)!=1 or not re.match(r"INTEGER\s+PRIMARY\s+KEY\b",schemas[0].get("id",""),re.I):continue
        funcs=[f for f in ast.parse(service).body if isinstance(f,ast.FunctionDef) and f.name==call.func.id]
        if len(funcs)!=1 or funcs[0].decorator_list:continue
        fn=funcs[0]
        body=fn.body[1:] if ast.get_docstring(fn) else fn.body
        if len(body)!=6:continue
        bind,cur,pattern,query,fetch,ret=body
        if not re.fullmatch(r"conn = _?get_connection\(\)",ast.unparse(bind)):continue
        if ast.unparse(cur)!="cur = conn.cursor()" or ast.unparse(fetch)!="rows = cur.fetchall()":continue
        if not isinstance(pattern,ast.Assign) or not isinstance(pattern.value,ast.JoinedStr):continue
        if not isinstance(query,ast.Expr) or not isinstance(query.value,ast.Call) or ast.unparse(query.value.func)!="cur.execute" or len(query.value.args)!=2:continue
        sql=query.value.args[0]
        if not isinstance(sql,ast.Constant) or not isinstance(sql.value,str):continue
        if not re.fullmatch(r"SELECT \* FROM "+table+r" WHERE \w+ LIKE \?(?: OR \w+ LIKE \?)*"," ".join(sql.value.split()),re.I):continue
        if not isinstance(ret,ast.Return) or not isinstance(ret.value,ast.ListComp) or len(ret.value.generators)!=1:continue
        comp=ret.value.generators[0]
        if comp.ifs or ast.unparse(comp.target)!="row" or ast.unparse(comp.iter)!="rows":continue
        expr=ast.unparse(ret.value.elt)
        if set(re.findall(r"\b\w+\b",expr))&{"query","rows","cur","conn"}:continue
        helper=(f"\n\ndef {getter}({key}: int):\n    {ast.unparse(bind)}\n    cur = conn.cursor()\n"
                f'    try:\n        cur.execute("SELECT * FROM {table} WHERE id = ?", ({key},))\n'
                '        row = cur.fetchone()\n    finally:\n        cur.close()\n'
                f'    if row is None:\n        raise KeyError("{stem} not found")\n    return {expr}\n')
        updated=linkage.replace(client,[(call,f"{getter}({key})")])
        return {owner:focused.validate(service,service.rstrip()+"\n"+helper),
                caller:focused.validate(client,supply(updated,owner,{getter}))}
    return {}


def local(files,checks):
    if not checks:return {}
    for f,src in files.items():
        if module(f) and "search_" in src:
            for dep in sorted(dependencies(src)&files.keys()):
                proposal=lookup(files,f,dep,checks)
                if proposal:return proposal
    return {}


def command(team,arg):
    g=team.g
    if g.get("state")!="paused" or not g.get("jobs") or any("done" not in j or "draft" in j for j in g["jobs"].values()) or any(g.get(k) for k in ("candidate","promoting","queue","interface_work","held_examples")):
        raise ValueError("Pair requires a paused swarm with completed files and no pending edits")
    parts=arg.split()
    if len(parts)!=3:raise ValueError("Use /swarm pair CALLER.py DEPENDENCY.py")
    _,caller,owner=parts
    files=trials.capture(team.p)
    stamp=trials.stamp(files)
    saved=g.get("http37")
    if not saved or saved["stamp"]!=stamp:raise ValueError("Run /swarm http with the current project first")
    sources={f:files[f].decode() for f in g["jobs"] if module(f)}
    if any(digest(src)!=g["jobs"][f]["done"] for f,src in sources.items()):raise ValueError("External edit detected")
    if not {caller,owner}<=sources.keys():raise ValueError("Choose two implementation modules")
    changes=lookup(sources,caller,owner,saved)
    if not changes:raise ValueError("No supported local lookup repair. No inference requested.")
    rounds.require(team,True)
    if trials.stamp({**files,**{f:s.encode() for f,s in changes.items()}}) in g.get("rejected_patches",[]):
        raise ValueError("This combined edit was previously rejected")
    base=trials.run(team,files,"Paired baseline")
    g["baseline"]=dict(stamp=stamp,results=base)
    try:
        if trials.trial(team,files,base,changes,"Replace collection search with an ID lookup",charge="local",refine=False):
            ui.note("Paired repair accepted • /failures for remaining issues")
    finally:team.save("paused")


def parse(reply,files,caller,owner):
    """Replace caller functions and supply one missing dependency helper."""
    if not module(caller) or not module(owner) or owner==caller or owner not in dependencies(files[caller]):
        raise ValueError("Choose an imported implementation dependency")
    parts=re.split(r"(?m)^# FILE: ([A-Za-z_]\w*\.py)[ \t]*$",focused.block(reply))
    if len(parts)!=5 or parts[0].strip() or set(parts[1::2])!={caller,owner}:
        raise ValueError("Provide exactly the requested two # FILE: sections")
    sections={k:ast.parse(v.strip()).body for k,v in zip(parts[1::2],parts[2::2])}
    for nodes in sections.values():
        if not nodes or any(not isinstance(n,ast.FunctionDef) or n.decorator_list for n in nodes):
            raise ValueError("Expected undecorated function definitions only")
        if len({n.name for n in nodes})!=len(nodes):raise ValueError("Duplicate function")
    if len(sections[owner])!=1:raise ValueError("Supply one new helper")
    helper=sections[owner][0]
    if helper.name.startswith("_") or re.search(r"\b"+helper.name+r"\b",files[owner]):
        raise ValueError("Expected a new public helper")
    if any(not isinstance(n,ast.Constant) for n in helper.args.defaults+list(filter(None,helper.args.kw_defaults))):
        raise ValueError("Only constant defaults allowed")
    if not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id==helper.name
               for fn in sections[caller] for n in ast.walk(fn)):
        raise ValueError("Caller must use the helper")
    old=files[caller]
    funcs={n.name:n for n in ast.parse(old).body if isinstance(n,ast.FunctionDef)}
    edits=[]
    for fn in sections[caller]:
        if fn.name not in funcs:raise ValueError("Unexpected caller function")
        before=funcs[fn.name]
        edits.append((before,focused.named(old,before,ast.unparse(fn))))
    client=supply(linkage.replace(old,edits),owner,{helper.name})
    updated=files[owner].rstrip()+"\n\n\n"+ast.unparse(helper)+"\n"
    changes={owner:focused.validate(files[owner],updated),caller:focused.validate(old,client)}
    problems=contracts.violations({**files,**changes})-contracts.violations(files)
    if problems:raise ValueError(sorted(problems)[0])
    return changes
