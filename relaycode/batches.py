"""Checkpoint independent unittest classes. Never execute source in the controller."""
import ast
import re
from .quality import cases, check_test, test_file

PROMPT="""Generate ONLY the next batch described in batch, overriding overall test counts.
Return Python source only. Use unittest.TestCase classes. Helper functions and server handler classes are allowed.
No module startup code, decorators or wildcard imports. Start fixtures in setUp and
register shutdown and close with addCleanup. Use loopback and ephemeral ports. Write distinct test_ methods
with meaningful assertions. Do not repeat covered scenarios. Use temporary storage.
For CLI tests invoke the real CLI using subprocess and sys.executable in EVERY test method.
Use exact contract argument types and units, not inferred units from model fields.
Each test has a fresh fixture; do not assume another test ran first.
Respect opening state, ordering, and error behavior from the shared rules."""

def target(path,job):
    if not test_file(path) or job.get("base") is not None or job.get("replacing"):
        return 0
    match=re.search(r'\b(\d{1,3})\s+(?:[\w-]+\s+){0,6}(?:tests|test cases)\b',job["goal"],re.I)
    n=int(match[1]) if match else 0
    return n if 6<=n<=100 else 0

def prepare(job,data):
    total=target(data["path"],job)
    if not total:
        job.pop("chunks",None)
        return
    state=job.setdefault("chunks",dict(total=total,names=[],source="",groups=0))
    count=len(state["names"])
    remaining=total-count
    size=min(1 if job.get("feedback") and count else 5,remaining)
    data["batch"]=dict(count=size,class_name="TestGroup"+str(state["groups"]+1),
                       covered=list(state["names"]),remaining=remaining)
    intro,sep,tail=job["goal"].partition("Cover: ")
    goals=job.get("scenarios") or (tail.split(" | ") if sep else [])
    if goals:
        # Lexical overlap orders suggestions only. It cannot certify coverage.
        def words(text):
            return set(re.findall("[a-z0-9]+",text.lower()))-{"test","tests","the","and","for","with","of","a"}
        known=[words(name) for name in state["names"]]
        def overlap(goal):
            terms=words(goal)
            return max((len(terms & k)/max(1,len(k)) for k in known),default=0)
        data["batch"]["suggestions"]=sorted(goals,key=overlap)[:size]
    context="" if sep and intro.startswith("Write 8 distinct unittest tests for the original task") else job["goal"]
    data["goal"]=f"Write {size} new tests only. Prioritize uncovered behavior. "+context

def fingerprint(method):
    body=[n for n in method.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant))]
    return ast.dump(ast.Module(body=body,type_ignores=[]))

def prune(tree,old,limit):
    """Filter only fresh TestCase methods. Never edit saved source."""
    seen={fingerprint(m) for _,m in cases(old)}
    names={m.name for _,m in cases(old)}
    added=skipped=0
    for cls in list(tree.body):
        if not isinstance(cls,ast.ClassDef) or not any(ast.unparse(b) in ("unittest.TestCase","TestCase") for b in cls.bases):
            continue
        tests=[m for _,m in cases(ast.Module(body=[cls],type_ignores=[]))]
        kept=0
        for m in tests:
            key=fingerprint(m)
            if key in seen or added>=limit:
                cls.body.remove(m)
                skipped+=1
                continue
            if m.name in names:
                if any(isinstance(n,ast.Attribute) and n.attr==m.name for n in ast.walk(cls)):
                    raise ValueError("Use unique independent test names")
                base=m.name
                i=2
                while m.name in names:
                    m.name=f"{base}_{i}"
                    i+=1
            names.add(m.name)
            seen.add(key)
            kept+=1
            added+=1
        if tests and not kept:
            tree.body.remove(cls)
    return skipped

def prefix(raw,truncated):
    text=re.sub(r'^\s*```(?:python3?|py)?[ \t]*\n','',raw,flags=re.I)
    text=re.sub(r'\n[ \t]*```\s*$', '',text)
    try:
        tree=ast.parse(text)
        if not truncated:
            return tree
    except SyntaxError:
        pass
    # Discard the entire trailing method even when a truncated expression parses.
    starts=list(re.finditer(r'(?m)^[ \t]+(?:async )?def \w*',text))
    if 2<=len(starts)<=24:
        for marker in reversed(starts[1:]):
            try:
                return ast.parse(text[:marker.start()])
            except SyntaxError:
                continue
    raise ValueError("No complete test group before damaged output")

def asserted(method,helpers,seen=()):
    if method.name in seen:return False
    for n in ast.walk(method):
        if isinstance(n,ast.Assert):return True
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute):
            if n.func.attr.startswith("assert"):return True
            if ast.unparse(n.func.value)=="self" and n.func.attr in helpers:
                if asserted(helpers[n.func.attr],helpers,seen+(method.name,)):return True
    return False


def merge(state,path,raw,truncated,deps):
    if len(raw.encode())>160000:raise ValueError("Oversized test group")
    tree=prefix(raw,truncated)
    old=ast.parse(state["source"])
    skipped=prune(tree,old,state["total"]-len(state["names"]))
    imports={}
    helpers={}
    classes=[]
    for node in old.body+tree.body:
        if isinstance(node,(ast.Import,ast.ImportFrom)):
            if isinstance(node,ast.ImportFrom) and node.module=="__future__":
                if all(a.name=="annotations" for a in node.names):continue
                raise ValueError("Omit future imports")
            for alias in node.names:
                key=alias.asname or alias.name.split(".")[0]
                binding=(getattr(node,"module",None),getattr(node,"level",0),alias.name)
                if key=="*" or key in imports and imports[key][0]!=binding:
                    raise ValueError("Use consistent explicit imports")
                imports[key]=(binding,node)
            continue
        if isinstance(node,ast.Expr) and isinstance(node.value,ast.Constant) and isinstance(node.value.value,str):continue
        if (isinstance(node,ast.If) and ast.unparse(node.test)=="__name__ == '__main__'"
                and not node.orelse and len(node.body)==1 and ast.unparse(node.body[0])=="unittest.main()"):continue
        if not isinstance(node,(ast.ClassDef,ast.FunctionDef)) or node.decorator_list:
            raise ValueError("Use imports, helper definitions and unittest classes without startup code")
        if isinstance(node,ast.ClassDef) and any(ast.unparse(b) in ("unittest.TestCase","TestCase") for b in node.bases):
            if len(node.bases)!=1 or any(isinstance(n,ast.Name) and n.id==node.name for n in ast.walk(node)):
                raise ValueError("Use plain TestCase and self references")
            node.name="TestGroup"+str(len(classes)+1)
            classes.append(node)
        else:
            if node.name.startswith("test_") or node.name in ("load_tests","setUpModule","tearDownModule"):
                raise ValueError("Keep tests and fixture lifecycle in TestCase classes")
            if node.name in helpers and ast.dump(helpers[node.name])!=ast.dump(node):
                raise ValueError("Conflicting helper "+node.name)
            helpers[node.name]=node
    if imports.keys() & helpers.keys() or (imports.keys()|helpers.keys()) & {c.name for c in classes}:
        raise ValueError("Conflicting module bindings")
    names=[]
    bodies=set()
    for cls in classes:
        methods={m.name:m for m in cls.body if isinstance(m,ast.FunctionDef) and not m.name.startswith("test")}
        for _,method in cases(ast.Module(body=[cls],type_ignores=[])):
            body=ast.dump(ast.Module(body=[n for n in method.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant))],type_ignores=[]))
            if method.name in names or body in bodies:raise ValueError("Duplicate test scenario "+method.name)
            if method.decorator_list or isinstance(method,ast.AsyncFunctionDef) or not asserted(method,methods):
                raise ValueError("Use a synchronous undecorated test with assertions • "+method.name)
            names.append(method.name)
            bodies.add(body)
    added=len(names)-len(state["names"])
    if skipped and not added:
        raise ValueError("Duplicate test scenarios only. Exercise a different public behavior.")
    if not 1<=added<=state["total"]-len(state["names"]):raise ValueError("Follow requested batch size")
    if path == "test_cli.py" and "cli.py" in deps:
        from .testintent import subprocess_case
        if any(not subprocess_case(m) for _,m in cases(tree)):
            raise ValueError("Each CLI test must directly invoke subprocess; service-only tests do not count")
    check_test(path,ast.unparse(tree),deps)
    source="\n".join(dict.fromkeys(ast.unparse(node) for _,node in imports.values()))
    source+="\n\n"+"\n\n".join(map(ast.unparse,[*helpers.values(),*classes]))+"\n"
    if len(source.encode())>160000:
        raise ValueError("Assembled test file too large")
    compile(source,path,"exec")
    check_test(path,source,deps)
    if skipped:print("Skipped repeated or excess methods •",skipped)
    return dict(total=state["total"],source=source,names=names,groups=len(classes))
