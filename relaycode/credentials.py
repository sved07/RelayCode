"""Interactive provider setup. Only native credential stores may persist keys."""
import getpass
import json
import os
import sys
import warnings

KEYS = {"groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY",
        "nvidia": "NVIDIA_API_KEY", "hf": "HF_TOKEN"}
OPT_IN = {"groq", "nvidia"}
ACCOUNT = "api-key"
_records = {}
_unreadable = set()
_disabled = False
_backend = None
_flags = {}
UNAVAILABLE = "Secure storage unavailable or locked. Use environment variables or unlock your OS keyring."


def native_store():
    # Select bundled native backends explicitly. Do not load third-party or
    # plaintext backends via configuration or entry-point discovery.
    try:
        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring
        elif sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        elif sys.platform.startswith("linux"):
            from keyring.backends.SecretService import Keyring
            try:
                if Keyring.priority <= 0:
                    raise RuntimeError()
                return Keyring()
            except Exception:
                from keyring.backends.kwallet import DBusKeyring as Keyring
        else:
            return None
        return Keyring() if Keyring.priority > 0 else None
    except Exception:
        return None


def service(provider):
    return "org.relaycode.cli." + provider


def valid(value):
    return isinstance(value, str) and value.isascii() and value.isprintable() and bool(value) and " " not in value


def load(ignore=False, only="all"):
    global _backend, _disabled
    _records.clear()
    _unreadable.clear()
    _disabled = ignore
    _backend = None if ignore else native_store()
    if _backend is None:
        return
    for p in KEYS:
        if only not in ("all", p):
            continue
        try:
            raw = _backend.get_password(service(p), ACCOUNT)
            if raw is None:
                continue
            row = json.loads(raw)
            if not valid(row["key"]) or type(row["enabled"]) is not bool:
                raise ValueError()
            _records[p] = row
        except Exception:
            _unreadable.add(p)
            print(p, "• could not read saved credential. Check your OS keyring.")


def token(provider):
    env = os.getenv(KEYS[provider])
    if env:
        return env
    row = _records.get(provider)
    return row["key"] if row and row["enabled"] else ""


def redact(text):
    for row in tuple(_records.values()):
        text = text.replace(row["key"], "[hidden]")
    return text


def confirmed(p):
    row = _records.get(p)
    return bool(row and row["enabled"] and token(p) == row["key"])


def yes(prompt):
    return input(prompt + " [y/N] ").strip().lower() in ("y", "yes")


def hidden(p):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(p + " API key (hidden, blank cancels) > ").strip()
        except (getpass.GetPassWarning, OSError):
            print("Cannot hide input. No key was read.")
            return ""


def save(p, value, enabled=True):
    if _backend is None or p in _unreadable or not valid(value):
        return False
    if enabled and p in OPT_IN and not yes("Confirm unbilled free access for this " + p + " key"):
        print("Unchanged.")
        return False
    row = dict(key=value, enabled=enabled)
    try:
        _backend.set_password(service(p), ACCOUNT, json.dumps(row))
    except Exception:
        print("Could not save", p, "• check the OS keyring.")
        return False
    _records[p] = row
    print(p, "• saved" if enabled else "• disabled")
    if os.getenv(KEYS[p]) and (not enabled or token(p) != value):
        print(KEYS[p], "still takes priority. Unset it and restart to use saved preferences.")
    return True


def remove(p):
    if p not in _records:
        print(p, "• no readable saved key")
        return False
    try:
        _backend.delete_password(service(p), ACCOUNT)
    except Exception:
        print("Could not delete", p, "• check the OS keyring.")
        return False
    del _records[p]
    print(p, "• removed from this device")
    if os.getenv(KEYS[p]):
        print(KEYS[p], "is still set in the environment.")
    return True


def status():
    if _disabled:
        print("OS storage disabled for this session.")
    elif _backend is None:
        print(UNAVAILABLE)
    for i, (p, name) in enumerate(KEYS.items(), 1):
        row = _records.get(p)
        state = "unreadable" if p in _unreadable else "not saved"
        if row:
            state = "saved" if row["enabled"] else "disabled"
        if os.getenv(name):
            state += " • environment override"
            if p in OPT_IN and not confirmed(p) and not _flags.get(p):
                state += " • requires --" + p + "-free"
        print(i, p, "•", state)


def manage(command="config", provider=None):
    status()
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        if command != "config":
            print("Use an interactive terminal for credential changes.")
        return command == "config"
    if _backend is None:
        return command == "config"
    print("Settings apply across projects. Environment variables take priority.")
    if command == "config":
        action = input("Choose setup, enable, disable, logout or Enter to finish > ").strip().lower()
        if not action:
            return True
        if action not in ("setup", "enable", "disable", "logout"):
            print("Unknown action.")
            return False
        command = action
    if provider is None:
        prompt = "Providers by number or name, separated by spaces"
        if command == "logout":
            prompt += " (or all)"
        answer = input(prompt + " > ").lower().replace(",", " ").split()
    else:
        answer = [provider]
    choices = {str(i): p for i, p in enumerate(KEYS, 1)}
    targets = list(dict.fromkeys(choices.get(x, x) for x in answer))
    if command == "logout" and targets == ["all"]:
        targets = list(_records) + sorted(_unreadable)
    if not targets:
        print("No changes.")
        return True
    if any(p not in KEYS for p in targets):
        print("Unknown provider. Use groq, openrouter, nvidia or hf.")
        return False
    if command == "logout" and not yes("Remove local keys for " + ", ".join(targets) + "? This does not revoke them at the provider."):
        return False
    success = True
    for p in targets:
        if p in _unreadable:
            print(p, "• unlock the credential store first")
            success = False
        elif command == "logout":
            success = remove(p) and success
        elif command == "setup":
            if p in _records and not yes("Replace the saved " + p + " key?"):
                continue
            env = os.getenv(KEYS[p])
            value = env if env and yes("Save the current " + KEYS[p] + " value?") else hidden(p)
            if not valid(value):
                print(p, "• blank or invalid key, unchanged")
                success = False
            else:
                success = save(p, value) and success
        elif p in _records:
            success = save(p, _records[p]["key"], command == "enable") and success
        else:
            print(p, "• run setup first")
            success = False
    return success


def apply_flags(target):
    for p in OPT_IN:
        setattr(target, p + "_free", _flags.get(p, False) or confirmed(p))


def start(args, wizard=False, only="all"):
    _flags.clear()
    _flags.update(groq=args.groq_free, nvidia=args.nvidia_free)
    load(args.no_keyring, only)
    if wizard and not _disabled and not _records and not any(token(p) for p in KEYS):
        if sys.stdin.isatty() and sys.stdout.isatty():
            if _backend is None:
                print(UNAVAILABLE)
            elif yes("Welcome to RelayCode. Set up provider keys now?"):
                manage("setup")
    apply_flags(args)


def command(action, argv):
    import argparse
    manager = argparse.ArgumentParser(prog="relaycode " + action)
    if action != "config":
        choices = list(KEYS) + (["all"] if action == "logout" else [])
        manager.add_argument("provider", nargs="?", choices=choices)
    options = manager.parse_args(argv)
    try:
        load()
        if not manage(action, getattr(options, "provider", None)):
            raise SystemExit(1)
    except (KeyboardInterrupt, EOFError):
        print("Credential management stopped.")
        raise SystemExit(1)
