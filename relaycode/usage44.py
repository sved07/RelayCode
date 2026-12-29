"""Normalize reported counts without guessing for missing or failed requests."""

def total(reply):
    if not isinstance(reply,dict):return None
    extra=reply.get("x_groq")
    for u in (reply.get("usage"),extra.get("usage") if isinstance(extra,dict) else None):
        if not isinstance(u,dict):continue
        value=u.get("total_tokens")
        if value is None:
            a,b=u.get("prompt_tokens"),u.get("completion_tokens")
            if not all(type(v) is int and v>=0 for v in (a,b)):continue
            value=a+b
        if type(value) is int and 0<value<10**10:return value
    return None
