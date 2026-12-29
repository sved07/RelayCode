"""Defensive checks for direct tools. Executed code still has user privileges."""
import os
import sys
import re
from pathlib import Path

CREDENTIAL = re.compile(
    r"(?i)(?<![a-z0-9])(?:nvapi-|AIza|sk-|gsk_|hf_|ghp_|github_pat_|glpat-|xox[baprs]-)[\w-]{12,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\bBearer[ \t]+[\w.~/+=-]{12,}"
    r"|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"
)


def redact(text):
    from .credentials import redact as redact_saved
    text = redact_saved(text)
    for key in ("GROQ_API_KEY", "HF_TOKEN", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY"):
        value = os.getenv(key)
        if value:
            text = text.replace(value, "[hidden]")
    return CREDENTIAL.sub("[hidden]", text)


def outbound(value):
    if isinstance(value, list):
        return [outbound(v) for v in value]
    if isinstance(value, dict):
        return {k: outbound(v) for k, v in value.items()}
    return redact(value) if isinstance(value, str) else value


def private_name(name):
    n = name.casefold()
    return (n.startswith(".") or n in {
        "agents.md", "node_modules", "venv", "__pycache__", "id_rsa", "id_dsa",
        "id_ecdsa", "id_ed25519", "credentials.json", "credentials", "sessions.db",
        "secrets.json", "secrets.yaml", "secrets.yml", "secrets.toml", "service-account.json"
    } or n.endswith((".pem", ".key", ".p12", ".pfx", ".env", ".kdbx", ".jks"))
        or ".env." in n or not name.isprintable())


def command(argv):
    exe = Path(argv[0]).name.casefold().removesuffix(".exe")
    if exe in {"sh","bash","zsh","fish","dash","ksh","csh","tcsh","cmd","powershell","pwsh",
               "sudo","su","doas","runas","rm","rmdir","unlink","del","erase","rd","shred",
               "dd","mkfs","diskutil","shutdown","reboot","chmod","chown","curl","wget",
               "ssh","scp","sftp","rsync","env","xargs","printenv","security","mv","move"}:
        raise ValueError("Blocked direct command. Run it yourself outside RelayCode if needed.")
    if exe == "git" and (len(argv)<2 or argv[1] not in {"diff","status","log","show","ls-files","rev-parse","grep"}):
        raise ValueError("Only direct Git inspection commands are supported")
    if exe == "find" and set(argv[1:]) & {"-delete","-exec","-execdir","-ok","-okdir"}:
        raise ValueError("Blocked modifying find action")
    for i,arg in enumerate(argv):
        if redact(arg)!=arg:
            raise ValueError("Credential detected in command")
        if not i and arg==sys.executable:
            continue
        path=Path(arg.split("=",1)[-1] if arg.startswith("-") else arg)
        if any(part==".." or private_name(part) for part in path.parts):
            raise ValueError("Protected command path")
        if i and path.is_absolute():
            raise ValueError("Use project-relative arguments for direct commands")
