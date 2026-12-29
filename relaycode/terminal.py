"""Dependency-free terminal rendering and chat stream assembly."""
import json
import os
import re
import sys
import time


def paint(text, code):
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        return text
    return f"\033[{code}m{text}\033[0m"


def highlight(diff):
    def color(line):
        if line.startswith(("@@", "+++", "---")):
            return paint(line, "36")
        if line.startswith(("+","-")):
            return paint(line,"32" if line.startswith("+") else "31")
        return line
    return "\n".join(map(color,diff.splitlines()))


def shortcuts(commands):
    if not sys.stdin.isatty():
        return
    try:
        import readline
        readline.set_completer_delims(" \t\n")
        readline.set_completer(lambda s,i: next(iter([c for c in commands if c.startswith(s)][i:]),None))
        readline.parse_and_bind("bind ^I rl_complete" if "libedit" in (readline.__doc__ or "")
                                or getattr(readline,"backend","")=="editline" else "tab: complete")
    except (ImportError,AttributeError,ValueError):
        pass


def assemble(lines):
    """Never release partial actions, internal reasoning or raw tokens to tools."""
    calls = {}
    text = []
    reason = None
    usage = {}
    count = 0
    last = 0
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        event = json.loads(data)
        from .usage44 import total
        if total(event) is not None:
            usage=event.get("usage") if total({"usage":event.get("usage")}) else event["x_groq"]["usage"]
        if event.get("error"):
            raise ValueError("Provider stream error")
        for choice in event.get("choices",[]):
            delta = choice.get("delta") or {}
            reason = choice.get("finish_reason") or reason
            part = delta.get("content") or ""
            text.append(part)
            count += len(part)
            for call in delta.get("tool_calls") or []:
                fn = calls.setdefault(call.get("index",0),{"name":"","arguments":""})
                for key in fn:
                    part = (call.get("function") or {}).get(key) or ""
                    fn[key] += part
                    count += len(part)
            if count > 1000000:
                raise ValueError("Oversized stream")
            if sys.stdout.isatty() and time.monotonic()-last > .15:
                last = time.monotonic()
                print(f"\r  Receiving • {count:,} characters",end="",flush=True)
    if last:
        print("\r"+" "*50+"\r",end="",flush=True)
    if reason is None:
        raise ValueError("Interrupted stream")
    return {"usage":usage,"choices":[{"finish_reason":reason,"message":{"content":"".join(text),
            "tool_calls":[{"function":calls[k]} for k in sorted(calls)]}}]}
