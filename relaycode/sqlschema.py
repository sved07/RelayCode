"""Static SQLite contract evidence; never execute project Python or SQL."""
import ast
import re
import symtable


def describe(source):
    result = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        for match in re.finditer(r'\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w]+)\s*\(', node.value, re.I):
            start = match.end(); depth = 1; quote = None; fields = []; pos = start
            for i in range(start, len(node.value)):
                ch = node.value[i]
                if quote:
                    if ch == quote: quote = None
                    continue
                if ch in "'\"`": quote = ch
                elif ch == '(': depth += 1
                elif ch == ')': depth -= 1
                if (ch == ',' and depth == 1) or depth == 0:
                    fields.append(node.value[pos:i].strip()); pos = i+1
                if depth == 0: break
            if depth: continue
            columns = {}
            for field in fields:
                parts = field.split(None, 1)
                if len(parts)!=2 or parts[0].upper() in ('PRIMARY','FOREIGN','CHECK','UNIQUE','CONSTRAINT'): continue
                columns[parts[0]] = parts[1]
            result[match[1]] = columns
    return result


def missing_columns(source, schemas):
    notes=[]
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Constant) or not isinstance(node.value,str): continue
        for m in re.finditer(r'\bINSERT\s+(?:OR\s+\w+\s+)?INTO\s+(\w+)\s*\(([^()]+)\)\s*VALUES\b',node.value,re.I):
            cols={x.strip().lower() for x in m[2].split(',')}
            for table,fields in schemas.items():
                if table.lower()!=m[1].lower(): continue
                for name, spec in fields.items():
                    if name.lower() not in cols and re.search(r'\bNOT\s+NULL\b',spec,re.I) and not re.search(r'\bDEFAULT\b|\bPRIMARY\s+KEY\b|\bGENERATED\b',spec,re.I):
                        notes.append(f'INSERT into {table} omits required column {name} ({spec}); supply a contract-consistent value or reconcile schema. Do not invent a default.')
    return sorted(set(notes))


def repair_import(source, issue):
    if not re.search(r"NameError: name 'sqlite3' is not defined",issue): return None
    table=symtable.symtable(source,'<draft>','exec')
    if 'sqlite3' in table.get_identifiers() and table.lookup('sqlite3').is_assigned(): return None
    if 'sqlite3' in table.get_identifiers() and table.lookup('sqlite3').is_imported(): return None
    tree=ast.parse(source)
    if not any(isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='sqlite3' for n in ast.walk(tree)): return None
    index=0
    for n in tree.body:
        if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str) or isinstance(n,ast.ImportFrom) and n.module=='__future__': index=n.end_lineno
        else: break
    lines=source.splitlines(keepends=True); lines.insert(index,'import sqlite3\n'); result=''.join(lines); ast.parse(result); return result
