"""Acceptance comparisons shared by static checks and isolated probes."""
import datetime
import math
import re

TYPES={"str":str,"dict":dict,"list":list,"int":int,"float":float,"bool":bool,"null":type(None)}
OPS=("gt","ge","lt","le","nonempty")

def typed(value,name):
    if name=="date":
        if type(value) is not str: return False
        try: return datetime.date.fromisoformat(value).isoformat()==value
        except ValueError: return False
    return type(value) is TYPES[name]

def numeric(x):
    return type(x) is int or type(x) is float and math.isfinite(x)

def validate(case):
    mode=case.get("match","exact")
    expected=case.get("expect")
    if mode not in ("exact","contains","allow","schema","predicate","reference"):
        raise ValueError("Unknown acceptance match mode")
    if mode!="exact" and "expect" not in case: raise ValueError("Matching requires expect")
    if mode in ("contains","allow","schema") and (not isinstance(expected,dict) or not expected):
        raise ValueError("Expected nonempty object")
    if "extra_fields" in case and mode!="allow": raise ValueError("Unexpected extra_fields")
    if mode in ("schema","allow"):
        fields=expected if mode=="schema" else case.get("extra_fields")
        if not isinstance(fields,dict) or not fields or any(type(v) is not str or v not in (*TYPES,"date") for v in fields.values()):
            raise ValueError("Each field needs a supported type")
        if mode=="allow" and fields.keys()&expected.keys(): raise ValueError("Required fields cannot be optional")
    if mode=="predicate":
        if not isinstance(expected,dict) or expected.get("op") not in OPS:
            raise ValueError("Invalid predicate operator")
        if expected["op"]=="nonempty":
            if set(expected)!={"op"}: raise ValueError("nonempty takes no value")
        elif set(expected)!={"op","value"} or not numeric(expected["value"]):
            raise ValueError("Expected a finite number")
    if mode=="reference":
        if not isinstance(expected,str) or not re.fullmatch(r"@ref/[A-Za-z]\w*(?:\.[A-Za-z]\w*)?",expected):
            raise ValueError("Expected a setup reference")
        if expected.split("/")[1].split(".")[0] not in [s.get("save") for s in case.get("setup",[])]:
            raise ValueError("Unknown result reference")

def compare(actual,expected,path="$",subset=False,extras=None):
    if type(actual)!=type(expected):
        return f"{path} expected {type(expected).__name__}, got {type(actual).__name__}"
    if isinstance(expected,dict):
        for k,v in expected.items():
            if k not in actual: return f"{path} missing field {k}"
            err=compare(actual[k],v,path+"."+str(k),subset)
            if err: return err
        if not subset:
            remaining=actual.keys()-expected.keys()
            unknown=remaining-(extras or {}).keys()
            if unknown: return path+" unexpected fields "+", ".join(sorted(map(str,unknown)))
            for k in remaining:
                if not typed(actual[k],extras[k]): return f"{path}.{k} expected {extras[k]}"
    elif isinstance(expected,list):
        if len(actual)!=len(expected): return path+" list length differs"
        for i,(a,b) in enumerate(zip(actual,expected)):
            err=compare(a,b,f"{path}[{i}]",subset)
            if err:return err
    elif actual!=expected:
        return path+" expected "+repr(expected)[:100]+" got "+repr(actual)[:100]
    return ""

def mismatch(case,actual,resolve=None):
    validate(case)
    if "raises" in case: return "expected exception "+case["raises"]
    if "expect_type" in case:
        return "" if type(actual).__name__==case["expect_type"] else "expected "+case["expect_type"]
    mode=case.get("match","exact")
    expected=case["expect"]
    if mode=="schema":
        if type(actual) is not dict: return "expected an object"
        for k,t in expected.items():
            if k not in actual or not typed(actual[k],t): return f"$.{k} missing or expected {t}"
        return ""
    if mode=="predicate":
        op=expected["op"]
        if op=="nonempty": ok=type(actual) in (str,dict,list) and bool(actual)
        else:
            v=expected["value"]
            ok=numeric(actual) and {"gt":actual>v,"ge":actual>=v,"lt":actual<v,"le":actual<=v}[op]
        return "" if ok else "predicate failed "+op
    if mode=="reference": expected=resolve(expected)
    return compare(actual,expected,subset=mode=="contains",extras=case.get("extra_fields"))
