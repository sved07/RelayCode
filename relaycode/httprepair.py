"""Local proposals for pinned HTTP checks. Never generate test changes."""
import ast
import re
from . import focused, httpcheck, linkage, paired, rounds, trials, ui, testintent
from .project import digest


def functions(source):
    return {n.name:n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef)}


def library(files,saved):
    """Adapt a known library dispatcher only when its service supports the aliases."""
    if saved["plan"]!=httpcheck.library():return {}
    broken={(row[0],re.sub(r"/[0-9]+(?=/|$)","/:id",row[1]),row[3]) for row,msg in zip(saved["plan"]["checks"],saved["results"]) if msg}
    raw=files.get("router.py","")
    service=functions(files.get("service.py",""))
    handler=functions(raw).get("handle_request")
    if not handler or "service.py" not in paired.dependencies(raw):return {}
    if not {"checkout_book","return_book","update_book"}<=service.keys():return {}
    nodes=list(ast.walk(handler))
    guards={ast.unparse(n.test):n for n in nodes if isinstance(n,ast.If)}
    checkout=guards.get("parts == ['checkout'] and method == 'POST'")
    ret=guards.get("parts == ['return'] and method == 'POST'")
    if not checkout or not ret or checkout.orelse or ret.orelse:return {}
    edits=[]

    def replace(node,text):
        edits.append((node,text.replace("\n","\n"+" "*node.col_offset)))

    def assignment(node,expr):
        found=[n for n in ast.walk(node) if isinstance(n,ast.Assign) and ast.unparse(n)==expr]
        return found[0] if len(found)==1 else None

    if ("POST","/loans",201) in broken and "parts == ['loans']" not in ast.unparse(handler):
        call=assignment(checkout,"result = checkout_book(int(payload['book_id']), int(payload['borrower_id']), str(payload['due_date']))")
        src=ast.unparse(service["checkout_book"])
        if not call or "'loan_id':" not in src or not all(
                f"raise sqlite3.IntegrityError('{kind} not found')" in src for kind in ("Book","Borrower")):
            return {}
        replace(checkout.test,"parts in (['checkout'], ['loans']) and method == 'POST'")
        replace(call,"""try:
    """+ast.unparse(call)+"""
except sqlite3.IntegrityError as exc:
    if str(exc) in ('Book not found', 'Borrower not found'):
        raise ValueError(str(exc)) from exc
    raise
if parts == ['loans']:
    result = {**result, 'id': result['loan_id']}""")

    if ("PUT","/loans/:id/return",200) in broken and "parts[2] == 'return'" not in ast.unparse(handler):
        if not assignment(ret,"result = return_book(int(payload['loan_id']))"):return {}
        replace(ret,"""if method == 'PUT' and len(parts) == 3 and parts[0] == 'loans' and parts[2] == 'return':
    _json_body(request)
    result = return_book(int(parts[1]))
    return {'status': 200, 'body': result}
"""+ast.unparse(ret))

    if ("PUT","/books/:id",404) in broken and "raise ValueError('Book not found')" in ast.unparse(service["update_book"]):
        update=assignment(handler,"result = update_book(book_id, payload)")
        if update and "raise KeyError(" not in ast.unparse(handler):
            replace(update,"""try:
    result = update_book(book_id, payload)
except ValueError as exc:
    if str(exc) == 'Book not found':
        raise KeyError('Book not found') from exc
    raise""")
    if not edits:return {}
    updated=linkage.replace(raw,edits)
    return {"router.py":focused.validate(raw,updated)}


def propose(files,saved):
    if not saved:return {},""
    joint=paired.local(files,saved)
    if joint:return joint,"Use an exact database lookup for GET by ID"
    return library(files,saved),"Reconcile loan routes and missing-resource errors"


def command(team):
    g=team.g
    if g.get("state")!="paused" or not g.get("jobs") or any("done" not in j or "draft" in j for j in g["jobs"].values()) or any(g.get(k) for k in ("candidate","promoting","queue","interface_work","held_examples")):
        raise ValueError("Reconciliation needs a paused swarm with all files applied and no pending edits")
    files=trials.capture(team.p)
    stamp=trials.stamp(files)
    saved=g.get("http37")
    if not saved or saved["stamp"]!=stamp:
        raise ValueError("Pin current HTTP checks with /swarm http library or /swarm http file")
    sources={f:files[f].decode() for f in g["jobs"] if f.endswith(".py")}
    if any(digest(src)!=g["jobs"][f]["done"] for f,src in sources.items()):
        raise ValueError("External edit detected")
    for warning in testintent.warnings(sources)[:8]:ui.note(warning)
    changes,reason=propose(sources,saved)
    if not changes:
        ui.note("No supported local HTTP repair. No model requests made.")
        return
    rounds.require(team,True)
    if trials.stamp({**files,**{f:s.encode() for f,s in changes.items()}}) in g.get("rejected_patches",[]):
        raise ValueError("Previously rejected repair. No request or test run needed.")
    team.targets=[]
    base=trials.run(team,files,"Reconciliation baseline")
    g["baseline"]=dict(stamp=stamp,results=base)
    try:
        if trials.trial(team,files,base,changes,reason,charge="local",refine=False,require_http_gain=True):
            ui.note("Reconciliation accepted • /failures for remaining issues")
    finally:team.save("paused")
