"""Checks for explicitly named deliverables and common Python test commands."""
import re
import sys
import hashlib
from pathlib import Path


def targets(task):
    if not re.search(r"\b(create|write|generate|build|implement|add)\b",task,re.I):
        return []
    return list(dict.fromkeys(re.findall(
        r"(?<![\w./-])[\w-]+(?:/[\w-]+)*\.(?:py|js|ts|tsx|html|css|md|json|go|rs|java|cpp)\b",task)))


def needs_tests(task):
    return bool(re.search(r"\b(?:run|execute|verify)\b[^.\n]{0,65}\b(?:tests?|unittest|pytest)\b",task,re.I))


def missing_files(project):
    missing = []
    for name in targets(project.state["task"]):
        try:
            if not project.path(name).is_file():
                missing.append(name)
        except (OSError, ValueError):
            missing.append(name)
    return missing


def snapshot(project):
    files = set(targets(project.state["task"])) | set(project.state.get("written",[]))
    files.update(name for name in project.listing() if name.endswith(".py"))
    h = hashlib.sha256()
    for name in sorted(files):
        p = project.path(name)
        h.update(name.encode()+b"\0")
        if p.is_file():
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def observe(project, action, result):
    s = project.state
    if result.startswith("Applied edit to ") and action["action"] in ("edit","replace_file","create_file"):
        s.setdefault("written",[]).append(action["path"])
        s.pop("tested",None)
    if action["action"] != "run":
        return
    s.pop("tested",None)
    args = action["argv"]
    name = Path(args[0]).name
    runner = (name in ("pytest","py.test") or
              ((args[0] == sys.executable or re.fullmatch(r"python(?:3(?:\.\d+)?)?",name)) and
               args[1:3] in (["-m","unittest"],["-m","pytest"])))
    log = result.partition("\n")[2]
    if runner and result.startswith("Exit 0 ") and (
            (re.search(r"(?m)^Ran [1-9]\d* tests? in ",log) and re.search(r"(?m)^OK(?:$| \()",log))
            or re.search(r"\b[1-9]\d* passed\b",log)):
        count=re.search(r"(?m)^Ran (\d+) tests? in ",log) or re.search(r"\b(\d+) passed\b",log)
        skipped=re.search(r"(?m)^OK \(.*?skipped=(\d+)",log)
        s["test_count"]=int(count[1])-(int(skipped[1]) if skipped else 0)
        if s["test_count"]<=0:
            return
        s["tested"]=snapshot(project)
        print("Test count •",s["test_count"],"across the selected suite")
        print("Verified • test runner exited successfully and reported tests.")


def outstanding(project, text):
    s = project.state
    if s["mode"] != "code":
        return ""
    missing = missing_files(project)
    if missing:
        return "Missing requested files. Use create_file for "+", ".join(missing)
    minimum=re.search(r"\b(?:at least\s+)?(\d+)\s+(?:(?:unit(?:test)?|integration|end-to-end)(?:\s+and\s+integration)?\s+)?tests?\b",s["task"],re.I)
    if minimum or needs_tests(s["task"]) or re.search(r"\btests? (?:all )?pass(?:ed)?\b",text,re.I):
        if not s.get("tested") or s["tested"] != snapshot(project):
            return "Tests unverified. Use run with python3 -m unittest -v or pytest after the last change."
        if minimum and s.get("test_count",0)<int(minimum[1]):
            return "Requested test count unverified. Run the requested suite and check the count."
    if re.search(r"\b(?:command[- ]line|cli)\b",s["task"],re.I) and "python" in s["task"].lower():
        names=[f for f in project.listing() if f.endswith(".py") and not Path(f).name.startswith("test")]
        if not any("__main__" in project.path(f).read_text(errors="ignore") or Path(f).name=="__main__.py" for f in names):
            return "Python CLI entry point missing. Add a runnable script with a __main__ guard and test its commands."
    return ""
