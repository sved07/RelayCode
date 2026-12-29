"""Conservative diagnostic reconciliation; never relax validation or assertions."""
import ast
import re
from .linkage import replace

def proposals(files, log):
    result=[]
    # Only a literal expected substring and actual exception text from unittest.
    for match in re.finditer(r'AssertionError: (.+?) not found in (.+)',log):
        try:
            expected,actual=map(ast.literal_eval,match.groups())
        except (ValueError,SyntaxError): continue
        if not all(isinstance(x,str) and 0<len(x)<160 for x in (expected,actual)): continue
        candidates={}
        for name,raw in files.items():
            if not name.endswith('.py') or name.split('/')[-1].startswith('test_'): continue
            edits=[]
            for n in ast.walk(ast.parse(raw)):
                if isinstance(n,ast.Raise) and isinstance(n.exc,ast.Call) and ast.unparse(n.exc.func)=='ValueError' and len(n.exc.args)==1 and isinstance(n.exc.args[0],ast.Constant) and n.exc.args[0].value==actual:
                    edits.append((n.exc.args[0],repr(expected)))
            if edits: candidates[name]=replace(raw,edits)
        if len(candidates)==1:
            result.append((candidates,'Align literal validation diagnostic without changing validation logic'))
    return result
