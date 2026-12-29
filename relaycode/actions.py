"""Provider-neutral action decoding. Only dispatch one proposal per observation."""
import json
import re

FIELDS = {
    "list": ("List project files", []),
    "read": ("Read a relative file path", ["path"]),
    "create_file": ("Create a missing file, never overwrite", ["path","content"]),
    "replace_file": ("Replace a file after reading it", ["path","content"]),
    "edit": ("Replace one unique literal substring after reading", ["path","old","new"]),
    "run": ("Propose a command as an argument array", ["argv"]),
    "done": ("Finish with a summary supported by observations", ["text"])
}


def tools(mode):
    result = []
    for name, (description, required) in FIELDS.items():
        if mode == "plan" and name not in ("list","read","done"):
            continue
        props = {key: {"type":"string"} for key in required}
        if name == "run":
            props["argv"] = {"type":"array","items":{"type":"string"}}
        if name == "read":
            props["offset"] = {"type":"integer","minimum":0}
        result.append({"type":"function","function":{
            "name":name, "description":description,
            "parameters":{"type":"object","required":required,"properties":props,
                          "additionalProperties":False}}})
    return result


def native_response(calls):
    if not isinstance(calls,list) or not calls:
        raise ValueError("Bad tool response")
    fn = calls[0]["function"]
    params = json.loads(fn["arguments"])
    if not isinstance(params,dict) or "action" in params:
        raise ValueError("Invalid arguments")
    if len(calls)>1:
        print("Multiple calls proposed. Reviewing the first, then requesting a fresh step.")
    return json.dumps(dict(params,action=fn["name"]))


def decode(text):
    raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$","",text.strip()).strip()
    decoder = json.JSONDecoder()
    actions = []
    while raw:
        obj, end = decoder.raw_decode(raw)
        actions.extend(obj if isinstance(obj,list) else [obj])
        raw = raw[end:].strip()
    # Normalize common final answer shapes only. Never guess a write or shell action.
    if len(actions)==1 and isinstance(actions[0],dict):
        item=actions[0]
        if item.get("action") in ("finish","final","complete","done",None) and set(item)<={
                "action","text","summary","answer","message","final"}:
            values=[v for k,v in item.items() if k!="action" and isinstance(v,str) and v.strip()]
            if len(values)==1:
                actions=[{"action":"done","text":values[0]}]
    if not actions or not all(isinstance(a,dict) and isinstance(a.get("action"),str)
                              and a["action"] in FIELDS for a in actions):
        raise ValueError("Expected a supported action")
    if len(actions)>1:
        print("Multiple records received. Processing only the first before requesting an updated step.")
    a = actions[0]
    for key in FIELDS[a["action"]][1]:
        if not isinstance(a.get(key), list if key=="argv" else str):
            raise ValueError("Invalid or missing "+key)
    return a
