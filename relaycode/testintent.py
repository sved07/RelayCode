"""Static test intent checks; never rewrite assertions or execute project code."""
import ast
from .quality import cases

def subprocess_case(method):
    return any(isinstance(n,ast.Call) and ast.unparse(n.func) in ('subprocess.run','subprocess.check_output','subprocess.check_call','subprocess.Popen') for n in ast.walk(method))

def cli_count(source):
    return sum(subprocess_case(m) for _,m in cases(ast.parse(source)))

def warnings(files):
    signatures={}
    for path,source in files.items():
        if path.endswith('.py') and not path.startswith('test_'):
            for n in ast.parse(source).body:
                if isinstance(n,ast.FunctionDef):
                    signatures[(path[:-3],n.name)]=n.args.posonlyargs+n.args.args
    out=[]
    for path,source in files.items():
        if not path.startswith('test_') or not path.endswith('.py'): continue
        tree=ast.parse(source)
        aliases={a.asname or a.name:(n.module,a.name) for n in tree.body if isinstance(n,ast.ImportFrom) for a in n.names}
        assigned={}
        for cls in (c for c in tree.body if isinstance(c,ast.ClassDef)):
            for method in cls.body:
                if not isinstance(method,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
                for n in ast.walk(method):
                    if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Store) and ast.unparse(n.value)=="self":
                        assigned.setdefault((cls.name,n.attr),set()).add(method.name)
        for cls,m in cases(tree):
            reads=set()
            for n in ast.walk(m):
                if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Load) and ast.unparse(n.value)=="self":
                    reads.add(n.attr)
                if not isinstance(n,ast.Call):continue
                if isinstance(n.func,ast.Name) and n.func.id in ("hasattr","getattr") and len(n.args)>=2 and ast.unparse(n.args[0])=="self" and isinstance(n.args[1],ast.Constant) and isinstance(n.args[1].value,str):
                    reads.add(n.args[1].value)
                if isinstance(n.func,ast.Attribute) and n.func.attr in ("assertRaises","assertRaisesRegex") and n.args:
                    target=ast.unparse(n.args[0])
                    if target in ("sqlite3.Row","sqlite3.Connection","sqlite3.Cursor","str","int","dict","list","None") or aliases.get(target)==("sqlite3","Row"):
                        out.append(f"{path}:{n.lineno} {m.name} expects {target} as an exception. Check the intended exception type.")
            for name in sorted(reads):
                writers=assigned.get((cls,name),set())
                if writers and m.name not in writers and all(w.startswith("test") for w in writers):
                    out.append(f"{path} {m.name} reads self.{name} set in another test. Each unittest case has a fresh instance.")
            for n in ast.walk(m):
                if not isinstance(n,ast.Call) or not isinstance(n.func,ast.Name): continue
                args=signatures.get(aliases.get(n.func.id),[])
                pairs=list(zip(args,n.args))+[(a,k.value) for k in n.keywords for a in args if a.arg==k.arg]
                for a,v in pairs:
                    if isinstance(v,ast.Constant) and a.annotation and ast.unparse(a.annotation)=='str' and type(v.value) in (int,float,bool):
                        out.append(f'{path}:{n.lineno} {cls}.{m.name}: {n.func.id} argument {a.arg} expects str, got {type(v.value).__name__}; check contract and fixture intent')
    return out
