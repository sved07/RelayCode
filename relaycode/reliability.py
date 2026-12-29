"""Conservative checks for newly generated code and repair proposals."""
import ast
import re


def lock_cycles(source):
    """Trace calls between methods while holding a known threading.Lock."""
    tree=ast.parse(source)
    constructors={a.asname or "Lock" for n in tree.body if isinstance(n,ast.ImportFrom)
                  and n.module=="threading" for a in n.names if a.name=="Lock"}
    constructors.update((a.asname or "threading")+".Lock" for n in tree.body if isinstance(n,ast.Import)
                        for a in n.names if a.name=="threading")
    found=set()
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef):continue
        methods={n.name:n for n in cls.body if isinstance(n,ast.FunctionDef)}
        locks=set()
        for node in ast.walk(methods.get("__init__",ast.Pass())):
            if isinstance(node,(ast.Assign,ast.AnnAssign)) and isinstance(node.value,ast.Call):
                if ast.unparse(node.value.func) in constructors:
                    for dest in node.targets if isinstance(node,ast.Assign) else [node.target]:
                        if ast.unparse(dest).startswith("self."):locks.add(ast.unparse(dest))
        if not locks:continue
        for lock in locks:
            visits=set()
            def scan(n,held,chain):
                if isinstance(n,(ast.FunctionDef,ast.ClassDef,ast.Lambda)):return
                if isinstance(n,ast.With):
                    for item in n.items:
                        if ast.unparse(item.context_expr)==lock:
                            if held:found.add(f"{cls.name} reacquires {lock} via {' -> '.join(chain)}")
                            held=True
                    for child in n.body:scan(child,held,chain)
                    return
                if held and isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute):
                    name=n.func.attr
                    if ast.unparse(n.func.value)=="self" and name in methods and (chain[0],name) not in visits:
                        visits.add((chain[0],name))
                        for child in methods[name].body:scan(child,True,chain+[name])
                for child in ast.iter_child_nodes(n):scan(child,held,chain)
            for name,fn in methods.items():
                for statement in fn.body:scan(statement,False,[name])
    return found


def identity_risks(source):
    """Spot replacement of an existing integer primary key in a state update."""
    tree=ast.parse(source)
    strings=[n.value for n in ast.walk(tree) if isinstance(n,ast.Constant) and isinstance(n.value,str)]
    keys={}
    for sql in strings:
        for table,pk in re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\(\s*(\w+)\s+INTEGER\s+PRIMARY\s+KEY",sql,re.I):
            keys[table.lower()]=pk.lower()
    for fn in ast.walk(tree):
        if not isinstance(fn,ast.FunctionDef):continue
        sql=" ".join(n.value.lower() for n in ast.walk(fn) if isinstance(n,ast.Constant) and isinstance(n.value,str))
        for table,pk in keys.items():
            if re.search(rf"delete\s+from\s+{table}\s+where\s+{pk}\s*=",sql):
                for columns in re.findall(rf"insert\s+into\s+{table}\s*\(([^)]+)\)",sql):
                    if pk not in [x.strip() for x in columns.split(",")]:
                        yield f"{fn.name} deletes and reinserts {table} without preserving {pk}"


def regression(old,new):
    risks=lock_cycles(new)-lock_cycles(old)
    if risks:return "Possible non-reentrant lock deadlock • "+sorted(risks)[0]
    previous=set(identity_risks(old))
    for risk in identity_risks(new):
        name=risk.split()[0]
        table=risk.split()[4]
        if risk not in previous and any(isinstance(fn,ast.FunctionDef) and fn.name==name and
                any(isinstance(n,ast.Constant) and isinstance(n.value,str) and re.search(rf"UPDATE\s+{table}\s+SET",n.value,re.I)
                    for n in ast.walk(fn)) for fn in ast.walk(ast.parse(old))):
            return "Identity risk • "+risk
    return ""


def test_contract(raw,task):
    if re.search(r"\b(?:schema|tables?|columns?|sql queries|database internals)\b",task,re.I):return
    tree=ast.parse(raw)
    for n in ast.walk(tree):
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in ("execute","executemany","executescript"):
            if n.args and isinstance(n.args[0],ast.Constant) and re.match(r"\s*(SELECT|UPDATE|DELETE|INSERT|PRAGMA)\b",str(n.args[0].value),re.I):
                raise ValueError("Test assumes private SQL storage. Verify behavior through the requested public API.")


def documentation(raw,task):
    if not re.search(r"\blicen[cs]e\b|\bMIT\b|Apache|GPL",task,re.I):
        if re.search(r"(?im)^\s*(?:#+\s*license\s*$|(?:this (?:project|software) is )?licensed under\b|license\s*[:–-]\s*\w)",raw):
            raise ValueError("Remove unrequested license claims.")
    if re.search(r"(?m)^\s*Ran \d+ tests? in [0-9.]+s\s*$",raw):
        raise ValueError("Document the test command without fabricated test results.")


def public_calls(raw,task,dependencies):
    """Check direct construction of a class whose interface the worker received."""
    tree=ast.parse(raw)
    from .evidence48 import conflict
    from .quality import cases
    for _,method in cases(tree):
        issue=conflict(method,task)
        if issue:raise ValueError(issue+" • "+method.name)
    interfaces={}
    for file,api in dependencies.items():
        if not file.endswith(".py") or not isinstance(api,str):continue
        for name in re.findall(r"(?m)^class (\w+)$",api):
            interfaces[(file[:-3].replace("/","."),name)]=set(re.findall(r"(?m)^"+name+r"\.(\w+)\(",api))
    imported={}
    for n in tree.body:
        if isinstance(n,ast.ImportFrom):
            for alias in n.names:
                if (n.module,alias.name) in interfaces:
                    imported[alias.asname or alias.name]=interfaces[n.module,alias.name]
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef):continue
        bound={}
        for n in ast.walk(cls):
            if not isinstance(n,ast.Assign) or not isinstance(n.value,ast.Call):continue
            typ=ast.unparse(n.value.func)
            for target in n.targets:
                key=ast.unparse(target)
                if typ in imported and key.startswith("self."):bound.setdefault(key,set()).update(imported[typ])
        for n in ast.walk(cls):
            if not isinstance(n,ast.Call) or not isinstance(n.func,ast.Attribute):continue
            obj,method=ast.unparse(n.func.value),n.func.attr
            if (obj in bound and method in {"close","shutdown","disconnect","dispose"} and
                    method not in bound[obj] and not re.search(r"\b"+method+r"\s*\(",task)):
                raise ValueError(f"{obj}.{method} is absent from the supplied interface. Use only declared lifecycle methods.")
            if ("http" in task.lower() and method in {"assertEqual","assertIn","assertRegex"} and
                    not re.search(r"response body|error text|message body",task,re.I) and
                    any(isinstance(a,ast.Constant) and a.value in ("Not Found","Too Many Requests","Bad Request","OK")
                        and str(a.value) not in task for a in n.args[:2]) and
                    any(ast.unparse(a).lower() in ("body","text","response.text","response_body") for a in n.args[:2])):
                raise ValueError("Unspecified HTTP body. Check the required status and behavior.")

def clean_new_readme(raw,task):
    """Remove a narrowly recognized generated license blurb from a new draft."""
    if re.search(r"\blicen[cs]e\b|\bMIT\b|Apache|GPL",task,re.I):
        return raw
    if re.search(r"copyright|SPDX|©",raw,re.I):
        return raw
    lines=raw.splitlines(True)
    fence=None
    keep=[]
    skip=False
    for line in lines:
        t=line.strip()
        if fence:
            keep.append(line)
            if re.fullmatch(re.escape(fence[0])+"{"+str(len(fence))+",}",t):fence=None
            continue
        marker=re.match(r"^(`{3,}|~{3,})",t)
        if marker:
            fence=marker[1]
        if re.fullmatch(r"#{1,6}\s+license",t,re.I):
            skip=True
            continue
        if re.fullmatch(r"(?:(?:this (?:project|software) is )?licensed under (?:the )?|license\s*[:–-]\s*)(?:MIT|Apache 2\.0|BSD)(?: license)?\.?",t,re.I):
            skip=False
            continue
        if skip and t:
            if re.fullmatch(r"(?:MIT|Apache 2\.0|BSD)(?: license)?\.?",t,re.I):
                skip=False
                continue
            return raw
        keep.append(line)
    return "".join(keep)
