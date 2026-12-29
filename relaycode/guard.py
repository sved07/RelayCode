"""Local independent evidence for the built-in inventory blueprint."""
import ast
from . import trials

def regression(old,new):
    from .reliability import regression as check
    issue=check(old,new)
    if issue:return issue
    def risks(source):
        tree=ast.parse(source)
        aliases={a.asname or a.name for n in tree.body if isinstance(n,(ast.Import,ast.ImportFrom)) for a in n.names}
        for fn in tree.body:
            if not isinstance(fn,ast.FunctionDef): continue
            if fn.name in aliases and any(isinstance(c,ast.Call) and isinstance(c.func,ast.Name) and c.func.id==fn.name for c in ast.walk(fn)):
                yield fn.name
    overlap=set(risks(new))-set(risks(old))
    if overlap:
        return "Recursive function shadows imported name "+sorted(overlap)[0]
    return ""

PROBES="""import unittest, tempfile, sys, subprocess, csv
from pathlib import Path
from db import connect
from service import add, move, low, history, value, export_csv
from validation import price_cents

class Inventory(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/'probe.db'
        self.db=connect(str(self.path))
        self.addCleanup(self.db.close)
        add(self.db,'Z','Widget','12.34',5)

    def test_prices(self):
        self.assertEqual(price_cents('12.34'),1234)
        for x in (1234,1.234,'1.234','0','-2'):
            with self.assertRaises(ValueError): price_cents(x)

    def test_low(self):
        add(self.db,'A','Small','1.00',1)
        self.assertEqual([p.sku for p in low(self.db,1)],['A'])
        self.assertEqual([p.sku for p in low(self.db,5)],['A','Z'])

    def test_opening(self):
        self.assertEqual(move(self.db,'Z',-5),0)
        self.assertEqual(history(self.db,'Z'),[5,-5])

    def test_rollback(self):
        with self.assertRaises(ValueError): move(self.db,'Z',-6)
        self.assertEqual(value(self.db),6170)
        self.assertEqual(history(self.db,'Z'),[5])

    def test_nonzero(self):
        with self.assertRaises(ValueError): move(self.db,'Z',0)

    def test_duplicate(self):
        with self.assertRaises(ValueError): add(self.db,'Z','Other','1',2)
        self.assertEqual(value(self.db),6170)

    def test_export(self):
        dest=self.root/'out.csv'
        export_csv(self.db,str(dest))
        with dest.open(newline='') as fh:
            self.assertEqual(list(csv.reader(fh)),[['sku','name','price','stock'],['Z','Widget','12.34','5']])

    def test_cli_selection(self):
        add(self.db,'A','Zebra','1',1)
        proc=subprocess.run([sys.executable,'cli.py','--db',str(self.path),'move','Z','1'],capture_output=True,text=True,timeout=10)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertEqual(proc.stdout.splitlines()[-1],'Z,Widget,12.34,6')
"""

def verify(team,files):
    if team.g.get("plan_source")!="local inventory":
        raise ValueError("Independent checks require the local inventory blueprint.")
    name="_relay_inventory_checks"
    if name+".py" in files: raise ValueError("Check filename already in use")
    report=trials.run(team,{**files,name+".py":PROBES.encode()},"Independent inventory checks",targets=[name])
    if report["count"]!=8 or report["skipped"] or len(set(report["ok"]))+len(report["errors"])!=8:
        raise ValueError("Independent suite incomplete")
    for key,trace in report["errors"]:
        print(key.split(".")[-1],trials.exception_line(trace)[:170])
    return set(report["ok"])

def baseline(team,files):
    key=trials.stamp(files)
    saved=team.g.get("independent",{})
    if saved.get("stamp")!=key:
        saved=dict(stamp=key,ok=sorted(verify(team,files)))
        team.g["independent"]=saved
        team.p.save()
    return set(saved["ok"])
