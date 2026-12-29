"""Conservative static/runtime-evidence repairs. Never execute source for inspection."""
import ast
import re
from pathlib import Path
from .linkage import replace

def literal(n):
    return n.value if isinstance(n,ast.Constant) and isinstance(n.value,str) else None

def attr(n,name):
    return isinstance(n,ast.Attribute) and n.attr==name

def call(n,name):
    return isinstance(n,ast.Call) and (attr(n.func,name) or isinstance(n.func,ast.Name) and n.func.id==name)

def test_file(f):
    return Path(f).stem.startswith("test_") or Path(f).stem.endswith("_test") or "tests" in Path(f).parts

def trees(files):
    result={}
    for f,raw in files.items():
        if f.endswith(".py"):
            try: result[f]=ast.parse(raw)
            except SyntaxError: pass
    return result

def imports(tree):
    return {a.asname or a.name:(n.module,a.name) for n in tree.body if isinstance(n,ast.ImportFrom) and not n.level for a in n.names}

def header(tree):
    """Insert imports after docstring/future imports, before application definitions."""
    body=tree.body
    start=0
    if body and isinstance(body[0],ast.Expr) and isinstance(body[0].value,ast.Constant) and isinstance(body[0].value.value,str): start=1
    while start<len(body) and isinstance(body[start],ast.ImportFrom) and body[start].module=="__future__": start+=1
    if start<len(body):
        node=body[start]
        return min([node.lineno,*[d.lineno for d in getattr(node,"decorator_list",[])]])-1
    return len(ast.unparse(tree).splitlines())

def add_import(raw,module,name=None,alias=None):
    tree=ast.parse(raw)
    line="from "+module+" import "+name if name else "import "+module
    if alias: line+=" as "+alias
    lines=raw.splitlines(keepends=True)
    lines.insert(header(tree),line+"\n")
    result="".join(lines)
    ast.parse(result)
    return result

def subcommands(tree):
    result={}
    for fn in tree.body:
        if not isinstance(fn,ast.FunctionDef): continue
        parents={n.targets[0].id for n in fn.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and call(n.value,"add_subparsers")}
        for n in fn.body:
            if (isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)
                and call(n.value,"add_parser") and isinstance(n.value.func,ast.Attribute)
                and isinstance(n.value.func.value,ast.Name) and n.value.func.value.id in parents and n.value.args and literal(n.value.args[0])):
                result[literal(n.value.args[0])]=(fn,n.targets[0].id)
    return result

def invocations(test,commands):
    found={c:[] for c in commands}
    for invocation in ast.walk(test):
        if not isinstance(invocation,ast.Call): continue
        name=ast.unparse(invocation.func).lower()
        if not ("cli" in name or "command" in name or name.endswith(".run") or name.endswith(".check_output")): continue
        if not invocation.args or not isinstance(invocation.args[0],ast.List): continue
        n=invocation.args[0]
        if not n.elts: continue
        command=literal(n.elts[0])
        if command not in found: continue
        # Only direct argument lists to functions which look like CLI launchers.
        found[command].append({literal(x) for x in n.elts[1:] if literal(x) and literal(x).startswith("--")})
    return found

def option_repair(files,parsed,log,docs=""):
    if "unrecognized arguments:" not in log: return {}
    changes={}
    for f,tree in parsed.items():
        if test_file(f) or Path(f).stem.startswith("test"): continue
        commands=subcommands(tree)
        if not commands: continue
        observed={c:[] for c in commands}
        for t,test in parsed.items():
            if not test_file(t) or t not in log: continue
            for c,v in invocations(test,commands).items(): observed[c].extend(v)
        edits=[]
        for cmd,(fn,var) in commands.items():
            if not observed[cmd]: continue
            # Avoid changing a command with explicitly observed positional-only calls.
            if any(not flags for flags in observed[cmd]): continue
            flags=set.union(*observed[cmd])
            for v in arguments(fn,var,cmd):
                if len(v.args)!=1 or not literal(v.args[0]) or not literal(v.args[0]).isidentifier(): continue
                name=literal(v.args[0]); flag="--"+name.replace("_","-")
                if flag not in flags: continue
                if any(k.arg not in ("type","help","choices","metavar") for k in v.keywords): continue
                # Require a failure naming this flag or corroborating README usage.
                if flag not in log and flag not in docs: continue
                update=ast.Call(func=v.func,args=[ast.Constant(flag)],keywords=[*v.keywords,ast.keyword(arg="required",value=ast.Constant(True))])
                edits.append((v,ast.unparse(update)))
        if edits: changes[f]=replace(files[f],edits)
    return changes

def database_repair(files,parsed,log):
    if "sqlite3.OperationalError: no such table:" not in log: return {}
    initializers=[]
    for f,tree in parsed.items():
        if test_file(f) or "/" in f: continue
        for n in tree.body:
            if not isinstance(n,ast.FunctionDef) or n.name not in ("init_db","initialize_db","init_database","initialize_database"): continue
            if n.decorator_list or len(n.args.args)!=1 or n.args.posonlyargs or n.args.kwonlyargs or n.args.vararg or n.args.kwarg: continue
            sql=" ".join(x.value for x in ast.walk(n) if isinstance(x,ast.Constant) and isinstance(x.value,str)).upper()
            if "CREATE TABLE IF NOT EXISTS" in sql and not re.search(r"\b(DROP|DELETE|TRUNCATE|ALTER)\b",sql):
                initializers.append((f,n.name))
    if len(initializers)!=1: return {}
    db,init=initializers[0]
    for f,tree in parsed.items():
        if f==db or test_file(f) or "/" in f or f not in log: continue
        if not subcommands(tree): continue
        # Locate a shared path provider used by multiple CLI handlers, and an
        # argparse dispatch after parsing. No new DB location is invented.
        providers=set()
        for n in tree.body:
            if isinstance(n,ast.FunctionDef) and not (n.args.args or n.args.posonlyargs or n.args.kwonlyargs or n.args.vararg or n.args.kwarg):
                if re.search(r"(db|database).*path|path.*(db|database)",n.name,re.I):
                    used=sum(any(call(x,n.name) for x in ast.walk(fn)) for fn in tree.body if isinstance(fn,ast.FunctionDef) and fn!=n)
                    if used>=2: providers.add(n.name)
        if len(providers)!=1: continue
        if any(call(n,init) for n in ast.walk(tree)): continue
        provider=next(iter(providers))
        for fn in tree.body:
            if not isinstance(fn,ast.FunctionDef) or fn.name!="main": continue
            parsed_args={n.targets[0].id for n in fn.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and call(n.value,"parse_args")}
            for n in fn.body:
                if not isinstance(n,ast.Expr) or not isinstance(n.value,ast.Call) or not isinstance(n.value.func,ast.Attribute): continue
                v=n.value.func
                if not isinstance(v.value,ast.Name) or v.value.id not in parsed_args or v.attr not in ("func","handler","callback"): continue
                alias="_relay_init_db"
                if alias in files[f]: continue
                lines=files[f].splitlines(keepends=True)
                lines.insert(n.lineno-1," "*n.col_offset+alias+"("+provider+"())\n")
                return {f:add_import("".join(lines),Path(db).stem,init,alias)}
    return {}

def dataclasses(parsed):
    return {n.name for f,t in parsed.items() if not test_file(f) for n in t.body if isinstance(n,ast.ClassDef)
            and any(ast.unparse(d).split("(")[0].split(".")[-1]=="dataclass" for d in n.decorator_list)}

def json_repair(files,parsed,log):
    names=set(re.findall(r"Object of type (\w+) is not JSON serializable",log)) & dataclasses(parsed)
    if not names: return {}
    changes={}
    for f,tree in parsed.items():
        if test_file(f) or f not in log: continue
        refs=imports(tree)
        types={n.name:ast.unparse(n.returns) for n in tree.body if isinstance(n,ast.FunctionDef) and n.returns}
        for local,(mod,name) in refs.items():
            for fn in getattr(parsed.get(str(mod)+".py"),"body",[]):
                if isinstance(fn,ast.FunctionDef) and fn.name==name and fn.returns: types[local]=ast.unparse(fn.returns)
        edits=[]
        for fn in tree.body:
            if not isinstance(fn,ast.FunctionDef): continue
            known={}
            for n in fn.body:
                if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name):
                    known[n.targets[0].id]=types.get(n.value.func.id,n.value.func.id)
            for n in ast.walk(fn):
                if not isinstance(n,ast.Call) or not isinstance(n.func,ast.Attribute) or ast.unparse(n.func) not in ("json.dumps","json.dump") or not n.args: continue
                a=n.args[0]
                if not isinstance(a,ast.Name) or known.get(a.id) not in names: continue
                if any(k.arg=="default" for k in n.keywords) or "_relay_asdict" in files[f]: continue
                edits.append((a,"_relay_asdict("+a.id+")"))
        if edits: changes[f]=add_import(replace(files[f],edits),"dataclasses","asdict","_relay_asdict")
    return changes

def calendar_repair(files,parsed,log):
    from datetime import date
    invalid=False
    for f,t in parsed.items():
        if not test_file(f) or f not in log: continue
        for n in ast.walk(t):
            if not isinstance(n,ast.FunctionDef) or n.name not in log or "date" not in n.name.lower() or "invalid" not in n.name.lower(): continue
            for x in ast.walk(n):
                value=literal(x)
                if value and re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):
                    try: date.fromisoformat(value)
                    except ValueError: invalid=True
    if not invalid: return {}
    for f,t in parsed.items():
        if test_file(f) or "_relay_date" in files[f]: continue
        for n in t.body:
            if not isinstance(n,ast.FunctionDef) or n.name!="validate_date" or len(n.args.args)!=1 or n.args.posonlyargs or n.args.kwonlyargs or n.args.vararg or n.args.kwarg: continue
            doc=ast.get_docstring(n) or ""
            if "YYYY-MM-DD" not in doc or "ISO" not in doc.upper(): continue
            body=n.body[1:] if ast.get_docstring(n) else n.body
            if len(body)!=1 or not isinstance(body[0],ast.If) or body[0].orelse: continue
            guard=body[0]
            if len(guard.body)!=1 or not isinstance(guard.body[0],ast.Raise): continue
            exc=guard.body[0].exc
            if not isinstance(exc,ast.Call) or not isinstance(exc.func,ast.Name) or exc.func.id!="ValueError" or len(exc.args)!=1 or not literal(exc.args[0]): continue
            arg=n.args.args[0].arg
            if ".match(" not in ast.unparse(guard.test) and ".fullmatch(" not in ast.unparse(guard.test): continue
            ind=" "*guard.col_offset
            lines=files[f].splitlines(keepends=True)
            lines.insert(guard.end_lineno,ind+"try:\n"+ind+"    _relay_date.fromisoformat("+arg+")\n"+ind+"except ValueError as exc:\n"+ind+"    raise ValueError("+repr(literal(exc.args[0]))+") from exc\n")
            return {f:add_import("".join(lines),"datetime","date","_relay_date")}
    return {}

def proposals(files,log,docs=""):
    p=trees(files)
    # Each independent candidate is tested against all previous passing tests.
    result=[]
    for changes,reason in [
        (json_repair(files,p,log),"Serialize verified dataclass return value with asdict"),
        (option_repair(files,p,log,docs),"Align argparse options with observed CLI calls"),
        (database_repair(files,p,log),"Initialize existing SQLite schema at CLI dispatch"),
        (calendar_repair(files,p,log),"Validate calendar dates using the existing ISO date contract")]:
        if changes: result.append((changes,reason))
    # Compose CLI parsing and database startup on the same source revision.
    flags=option_repair(files,p,log,docs)
    if flags:
        merged={**files,**flags}
        db=database_repair(merged,trees(merged),log)
        if db and set(db)==set(flags):
            result.insert(0,(db,"Align CLI arguments and initialize SQLite together"))
    return result

def hints(files,log):
    p=trees(files)
    notes=[]
    for f,t in p.items():
        if test_file(f): continue
        for n in t.body:
            if isinstance(n,ast.FunctionDef) and n.returns and ast.unparse(n.returns) in dataclasses(p):
                notes.append(f"{f}: {n.name} returns dataclass {ast.unparse(n.returns)}; use dataclasses.asdict for JSON rather than dumping object directly.")
        for cmd,(fn,var) in subcommands(t).items():
            options=[]
            for v in arguments(fn,var,cmd):
                options.extend(literal(a) for a in v.args if literal(a))
            notes.append(f"{f}: command {cmd}: {', '.join(options)}")
    for line in log.splitlines():
        if "Object of type" in line and "not JSON serializable" in line: notes.insert(0,line.strip()[:250])
    return notes[:18]

def conflicts(files,log):
    """Advisory only. Distinguish a fixture error from a product decision."""
    notes=[]
    parsed=trees(files)
    types=dataclasses(parsed)
    for f,t in parsed.items():
        if not test_file(f): continue
        for n in ast.walk(t):
            if not isinstance(n,ast.FunctionDef) or not n.name.startswith("test"): continue
            if n.name not in log: continue
            if "unhashable type" in log and "hash" in n.name:
                notes.append(f"{f} • {n.name}: mutable model hashability is a product choice; avoid unsafe_hash just to satisfy this test.")
            for x in ast.walk(n):
                if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id in types and not x.args and not x.keywords and "required positional argument" in log:
                    notes.append(f"{f} • {n.name}: {x.func.id}() assumes default constructor values; check the shared signature.")
                if isinstance(x,ast.AugAssign) and isinstance(x.target,ast.Attribute):
                    notes.append(f"{f} • {n.name}: mutates {x.target.attr}; review whether the public model is intended to be immutable.")
            # A constructor before an assertRaises block may itself raise.
            for i,stmt in enumerate(n.body):
                if not isinstance(stmt,ast.With) or not any(call(x.context_expr,"assertRaises") or call(x.context_expr,"assertRaisesRegex") for x in stmt.items): continue
                for prev in n.body[:i]:
                    if isinstance(prev,ast.Assign) and isinstance(prev.value,ast.Call) and isinstance(prev.value.func,ast.Name) and prev.value.func.id[:1].isupper():
                        notes.append(f"{f} • {n.name}: constructor {prev.value.func.id} is outside expected-exception block; verify intended validation boundary.")
    return list(dict.fromkeys(notes))[:10]

def arguments(fn,var,command):
    """Limit lookups to the active parser, including reused local names."""
    active=False
    for n in fn.body:
        if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id==var for x in n.targets):
            active=bool(call(n.value,"add_parser") and n.value.args and literal(n.value.args[0])==command)
        if active and isinstance(n,ast.Expr) and call(n.value,"add_argument") and isinstance(n.value.func,ast.Attribute) and ast.unparse(n.value.func.value)==var:
            yield n.value

def readme_issues(files,docs):
    """Inspect literal examples only. Never run or expand shell text."""
    import shlex
    notes=[]
    for f,tree in trees(files).items():
        commands=subcommands(tree)
        if not commands or test_file(f): continue
        for line in docs.replace("\\\n"," ").splitlines():
            if not re.match(r"^\s*(?:\$\s*)?python(?:3(?:\.\d+)?)?\s",line): continue
            try: words=shlex.split(line.strip().removeprefix("$").strip(),comments=True)
            except ValueError: continue
            if len(words)<3: continue
            if words[1]=="-m":
                if len(words)<4 or words[2].split(".")[-1]!=Path(f).stem: continue
                if words[2].replace(".","/")+".py" not in files:
                    notes.append(f"README • module {words[2]} does not match {f}")
                words=words[3:]
            elif Path(words[1]).name==Path(f).name: words=words[2:]
            else: continue
            cmd=words[0]
            if cmd.startswith("-"): continue
            if cmd not in commands:
                notes.append("README • unknown command "+cmd)
                continue
            flags={x.split("=")[0] for x in words[1:] if x.startswith("--")}
            known={"--help"}
            for arg in arguments(*commands[cmd],cmd):
                options={literal(a) for a in arg.args if literal(a) and literal(a).startswith("-")}
                known.update(options)
                if options and not options&flags and any(k.arg=="required" and isinstance(k.value,ast.Constant) and k.value.value is True for k in arg.keywords):
                    notes.append(f"README • {cmd} missing required option {sorted(options)[0]}")
            for flag in sorted(flags-known): notes.append(f"README • {cmd} has no {flag} option")
    return list(dict.fromkeys(notes))[:10]
