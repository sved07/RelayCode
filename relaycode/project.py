from contextlib import nullcontext
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import sqlite3
import subprocess
import tempfile

from .safety import redact, private_name, command
from .terminal import highlight

START = "<!-- relaycode:start -->"
END = "<!-- relaycode:end -->"


def clean(text):
    text = redact(text)
    text = re.sub(r"(?im)^.*(?:password|secret|token|api.?key)\s*[:=].+$", "[hidden]", text)
    return "".join(c for c in text if c in "\n\t" or c.isprintable())


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(text)
    try:
        if path.exists():
            tmp.chmod(path.stat().st_mode & 0o777)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Project:
    def __init__(self, root, home=None):
        self.root = Path(root).resolve()
        self.home = home or Path.home()/".relaycode"
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if (self.home/"sessions.db").is_symlink():
            raise ValueError("Refusing linked session database")
        self.db = sqlite3.connect(self.home/"sessions.db")
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions(root TEXT PRIMARY KEY, data TEXT)")
        row = self.db.execute("SELECT data FROM sessions WHERE root=?", (str(self.root),)).fetchone()
        self.state = json.loads(row[0]) if row else dict(mode="plan", task="", plan="", history=[],
                                                        events=[], cooldown={}, pending="", summary="")
        self.seen = {}
        self.excerpts = {}
        self.permissions="ask"
        self.shared=set()
        self.notes = self.root/"agents.md"
        if not self.notes.exists() and (self.root/"AGENTS.md").exists():
            self.notes = self.root/"AGENTS.md"
        if self.notes.is_symlink():
            raise ValueError("Refusing symlinked project memory")
        self.save()

    def archive(self):
        s=self.state
        if s.get("task"):
            s["past"]=(s.get("past",[])+[clean(s["task"])[:240]])[-20:]

    def undo(self,approve):
        stack=self.state.get("undo",[])
        if not stack:
            return "No recorded edit to undo."
        item=stack[-1]
        path=self.path(item["path"])
        def matches():
            return path.exists() and digest(path.read_bytes().decode())==item["after"]
        if not matches():
            return "File changed after edit. Undo refused."
        if not approve("Undo last agent edit to "+item["path"]+"?"):
            return "Undo declined"
        if self.path(item["path"])!=path or not matches():
            return "File changed during review."
        if item["before"] is None:
            path.unlink()
        else:
            atomic(path,item["before"])
        stack.pop()
        self.state.pop("tested",None)
        self.seen.pop(path,None)
        self.save("Undid edit to "+item["path"])
        return "Undone • "+item["path"]

    def memory(self):
        if self.notes.is_symlink():
            raise ValueError("Symlinked memory")
        return self.notes.read_text(encoding="utf8") if self.notes.exists() else ""

    def save(self, event=""):
        s = self.state
        if event:
            s["events"] = (s["events"]+[clean(event).replace("\n", " ")[:240]])[-16:]
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?)",
                            (str(self.root), json.dumps(s)))
        old = self.memory()
        if old.count(START) != old.count(END) or old.count(START)>1 or (
                START in old and old.index(END)<old.index(START)):
            raise ValueError("Repair RelayCode markers in project memory before continuing.")
        body = ["## RelayCode project handoff", "Mode • "+s["mode"],
                "Step "+str(s.get("step",0)), "### Checklist", *s.get("checklist",[]),
                "### Latest request", s["task"][:1200] or "Awaiting task",
                "### Plan", s["plan"][:2600] or "No plan yet",
                "### Progress", *["- "+v for v in s["events"]],
                "### Latest result", s["summary"][:1200] or "Pending",
                "### Next action", s["pending"] or "Awaiting user input"]
        block = START+"\n"+redact("\n\n".join(body)).replace(START,"").replace(END,"")+"\n"+END
        new = (old.split(START)[0]+block+old.split(END)[1] if START in old else
               old+("\n\n" if old else "")+block+"\n")
        if new != old:
            atomic(self.notes, new)

    def path(self, name):
        path = Path(name)
        if path.is_absolute() or not path.parts or ".." in path.parts:
            raise ValueError("Outside project")
        p = self.root
        for part in path.parts:
            p = p/part
            if p.is_symlink() or private_name(part):
                raise ValueError("Protected path")
        if p.exists() and p.stat().st_nlink>1:
            raise ValueError("Protected hard-linked file")
        if p.exists() and (not p.is_file() or p.stat().st_size > 160000):
            raise ValueError("Expected a small regular text file")
        return p

    def listing(self):
        items = []
        for base, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in
                             ("node_modules","venv","__pycache__","dist","build"))
            for f in sorted(files):
                rel = str((Path(base)/f).relative_to(self.root))
                try:
                    self.path(rel)
                    items.append(rel)
                except ValueError:
                    continue
                if len(items)>=120:
                    return items
        return items

    def tool(self, a, approve):
        op = a["action"]
        if op == "list":
            if not approve("Share project file names with enabled providers?"):
                return "Listing declined"
            return "\n".join(self.listing())
        if op == "read":
            p = self.path(a["path"])
            offset = max(0, int(a.get("offset", 0)))
            stat=p.stat()
            stamp=(stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
            cached=self.excerpts.get((p,offset))
            if cached and stamp==cached[0] and self.permissions=="remember":
                self.seen[p]=cached[1]
                return cached[2]
            raw = p.read_bytes().decode()
            signature=(p,digest(raw),offset)
            if not (self.permissions=="remember" and signature in self.shared) and not approve(
                    f"Share {p.relative_to(self.root)} from character {offset} with configured providers?"):
                return "Read declined"
            self.shared.add(signature)
            self.seen[p] = digest(raw)
            excerpt=raw[offset:offset+6000] + ("\n[more available]" if len(raw)>offset+6000 else "")
            if len(self.excerpts)>=32:
                self.excerpts.pop(next(iter(self.excerpts)))
            self.excerpts[p,offset]=(stamp,self.seen[p],excerpt)
            return excerpt
        if self.state["mode"] != "code":
            raise ValueError("Planning mode is read-only")
        if op in ("create_file", "replace_file", "edit"):
            p = self.path(a["path"])
            exists = p.exists()
            raw = p.read_bytes().decode() if exists else ""
            if op == "replace_file" and not exists:
                raise ValueError("Missing file. Use create_file.")
            if exists and (op == "create_file" or (op == "edit" and not a["old"] and raw)):
                return "Already exists, unchanged: "+a["path"]+". Read it if needed or continue to the next file."
            if exists and self.seen.get(p) != digest(raw):
                raise ValueError("Read current file before editing")
            before, after = (a["old"], a["new"]) if op == "edit" else (raw, a["content"])
            if exists and raw and (not before or raw.count(before)!=1):
                raise ValueError("Provide a unique exact existing substring")
            if not raw and before:
                raise ValueError("Use empty old for new files")
            updated = raw.replace(before, after, 1)
            if redact(updated)!=updated or redact(raw)!=raw:
                raise ValueError("Credential-like content detected. Edit this file locally.")
            if updated == raw and exists:
                return "No change"
            lines=list(difflib.unified_diff(raw.splitlines(),updated.splitlines(),
                         fromfile=str(p),tofile=str(p),lineterm=""))
            self.last_diff=clean("\n".join(lines))
            if len(lines)>45 and not self.state.get("full_diff") and self.permissions=="remember":
                lines=lines[:15]+[f"… {len(lines)-25} lines hidden • /diff shows latest edit …"]+lines[-10:]
            if not (getattr(self,"previewed",False) and not self.state.get("verbose")):
                print(highlight(clean("\n".join(lines))))
            if not approve("Apply edit to "+a["path"]+"?"):
                return "Edit declined"
            if self.path(a["path"]).exists()!=exists or (exists and p.read_bytes()!=raw.encode()):
                raise ValueError("File changed during review")
            if len(updated.encode()) > 160000:
                raise ValueError("File too large for review")
            if exists:
                atomic(p, updated)
            else:
                p.parent.mkdir(parents=True,exist_ok=True)
                with p.open("xb") as target:
                    target.write(updated.encode())
            if p.read_bytes() != updated.encode():
                raise ValueError("Write verification failed")
            print("Verified on disk •", clean(str(p)))
            self.state["undo"]=(self.state.get("undo",[])+[
                dict(path=a["path"],before=raw if exists else None,after=digest(updated))])[-10:]
            self.seen[p] = digest(updated)
            return "Applied edit to "+a["path"]
        if op == "run":
            args = a["argv"]
            if not isinstance(args,list) or not args or not all(isinstance(i,str) and i.isprintable() for i in args):
                raise ValueError("Invalid argv")
            if args[0] == "cd":
                raise ValueError("Fixed project root. Use /pwd.")
            args = list(args)
            command(args)
            # A generic Python command often fails on macOS where only python3 exists.
            # Use the running interpreter only if the requested generic alias is absent.
            if args[0] in ("python", "python3") and not shutil.which(args[0]):
                if not sys.executable or not os.path.isfile(sys.executable):
                    raise ValueError("Python executable unavailable. Launch RelayCode using python3.")
                print("Python alias unavailable • using", clean(sys.executable))
                args[0] = sys.executable
            elif not os.path.dirname(args[0]) and not shutil.which(args[0]):
                raise ValueError("Executable not on PATH: "+args[0])
            if "unittest" in args and (self.root/"tasks.json").exists():
                test = self.root/"test_task_manager.py"
                if test.is_file() and not test.is_symlink() and "DATA_FILE.unlink(" in test.read_text(errors="ignore"):
                    raise ValueError("Test code deletes tasks.json. Isolate test storage first.")
            if not approve("Run UNSANDBOXED and share output • "+shlex.join(args)+"?"):
                return "Command declined"
            env = {k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","TMPDIR","VIRTUAL_ENV")}
            # Same-second, same-size edits can match stale timestamp-based bytecode.
            tests=args[1:3] in (["-m","unittest"],["-m","pytest"])
            with (tempfile.TemporaryDirectory() if tests else nullcontext()) as cache:
                if cache:
                    env.update(PYTHONPYCACHEPREFIX=cache,PYTHONDONTWRITEBYTECODE="1")
                out = subprocess.run(args, cwd=self.root, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            return clean("Exit "+str(out.returncode)+" • "+shlex.join(args)+"\n"+redact(out.stdout.decode(errors="replace"))[-4500:])
        raise ValueError("Unknown action")
