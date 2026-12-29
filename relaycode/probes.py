"""Session-only model numbers and isolated, single-attempt inference checks."""
import json
import re
import time
from urllib.error import HTTPError

from .usage44 import total


def content(message):
    value=message.get("content")
    if isinstance(value,list):
        value="".join(x["text"] for x in value if isinstance(x,dict)
                      and x.get("type") in ("text","output_text") and isinstance(x.get("text"),str))
    return value if isinstance(value,str) else ""


def pause(router,route,exc):
    """Handle rate limits once for both diagnostics and generation."""
    from .router import delay
    p,m=route
    code=exc.code
    header=(exc.headers or {}).get("Retry-After")
    seconds=delay(header) if header else 60
    key=p+"/"+m
    if code==429:
        specific=False
        try:
            error=json.loads(exc.read(16384))["error"]
            specific=error.get("code")=="model_rate_limit_exceeded" or (
                "for model" in error.get("message","").lower() and m in error["message"])
        except (ValueError,OSError,AttributeError,TypeError,KeyError):
            pass
        if not specific:key=p
        reason="rate limited"
    elif code in (404,410):
        seconds=max(seconds,900)
        reason="unavailable"
    elif code in (500,502,503,504):
        reason="service unavailable"
    else:
        router.health[route]=f"HTTP {code}"
        return False
    router.health[route]=f"HTTP {code} {reason}"
    router.cooldown[key]=max(router.cooldown.get(key,0),time.time()+seconds)
    scope="provider" if key==p else "model"
    print(f"{p} {m} • HTTP {code} {reason} • {scope} cooldown {seconds}s")
    return True


def numbered(router):
    for route in router.routes:
        if route not in router.numbers:
            router.numbers[route]=len(router.numbers)+1
    return sorted(((router.numbers[r],r) for r in router.routes))


def select(router,arg):
    arg=arg.strip()
    rows=numbered(router)
    matches=[r for n,r in rows if arg in (str(n),r[1],"/".join(r)," ".join(r))]
    if len(matches)>1:
        raise ValueError("Ambiguous model. Use its number or PROVIDER MODEL.")
    if not matches:
        raise ValueError("Unknown model. Use /models for current numbers and exact names.")
    return matches[0]


def status(router,route):
    seconds=router.wait(*route)
    if seconds:
        if router.cooldown.get(route[0],0)>time.time():
            return f"provider rate limited • {seconds}s"
        return f"{router.health.get(route,'cooldown')} • {seconds}s"
    if route in router.pending:
        return "probe required" if route not in router.health else router.health[route]+" • re-probe required"
    state=router.health.get(route,"discovered")
    if state.startswith("HTTP "):return "last "+state+" • retry eligible"
    return state


def display(router,mode):
    if not router.routes:print("No free routes. Check keys and /refresh.")
    for n,r in numbered(router):
        print(n,*r,"•",status(router,r),"preferred" if router.preferred.get(mode)==r else "")


def one(router,route):
    from .router import eligible
    p,m=route
    if route not in router.routes or not router.enabled(p) or router.wait(*route):
        return False
    attempted=ok=False
    try:
        if p=="hf" and m not in eligible(p,router.transport(p)["data"]):
            router.health[route]="eligibility changed"
            router.pending.add(route)
            return False
        body={"model":m,"messages":[{"role":"user","content":"Reply with only the word OK."}],
              "max_tokens":256,"stream":False}
        if p=="groq":
            body["max_completion_tokens"]=body.pop("max_tokens")
            if m.startswith("openai/gpt-oss-"):body["reasoning_effort"]="low"
        if p=="openrouter":
            body["provider"]={"max_price":{"prompt":0,"completion":0}}
        if getattr(router,"budget",None):router.budget.reserve()
        router.requests+=1
        attempted=True
        reply=router.transport(p,body)
        usage=total(reply)
        if usage is not None:
            router.tokens+=usage
            router.measured+=1
        choice=reply["choices"][0]
        value=content(choice["message"]).strip()
        ok=choice.get("finish_reason") in (None,"stop") and bool(re.fullmatch(r"OK[.!]?",value,re.I))
        router.health[route]="verified" if ok else "unexpected reply"
    except HTTPError as exc:
        pause(router,route,exc)
    except (OSError,TypeError,AttributeError,ValueError,IndexError,KeyError):
        router.health[route]="transport or response error"
    finally:
        if ok:router.pending.discard(route)
        elif attempted:router.record_failure(route)
    return ok


def run(router,arg):
    arg=arg.strip()
    if not arg:raise ValueError("Use /probe PROVIDER, /probe NUMBER, /probe MODEL or /probe all.")
    from .router import KEYS
    if arg=="all" or arg in KEYS:
        targets=[r for _,r in numbered(router) if arg=="all" or r[0]==arg]
    else:
        targets=[select(router,arg)]
    if not targets:raise ValueError("No matching catalog routes. Check /doctor and provider flags.")
    print("Direct probes • fixed prompt only • no fallback • uses provider quota")
    passed=skipped=0
    for route in targets:
        if router.wait(*route):
            skipped+=1
            print("Skipped •",*route,status(router,route))
            continue
        ok=one(router,route)
        passed+=int(ok)
        print("PASS" if ok else "FAIL",*route,"•",status(router,route))
    print(f"{passed}/{len(targets)} verified • {skipped} skipped")
    return passed==len(targets)
