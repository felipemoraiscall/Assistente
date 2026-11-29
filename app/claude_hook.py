"""Instala os hooks do Claude Code (~/.claude/settings.json) que avisam o Claudinho."""
import json
import shutil
import time
from pathlib import Path

from config import HOOK_PORT

MARK = f"127.0.0.1:{HOOK_PORT}"


def hook_command(event: str) -> str:
    # curl.exe vem no Windows 10/11; funciona tanto via cmd quanto via Git Bash.
    return (f'curl -s -m 3 -X POST -H "Content-Type: application/json" '
            f'--data-binary @- http://{MARK}/{event}')


def settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def _has_ours(entries) -> bool:
    for e in entries or []:
        for h in e.get("hooks", []):
            if MARK in str(h.get("command", "")):
                return True
    return False


def install(path: Path | None = None) -> str:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        data = json.loads(raw) if raw else {}
        shutil.copy2(path, path.with_name(f"settings.backup-{int(time.time())}.json"))
    hooks = data.setdefault("hooks", {})
    changed = []
    for event, route in (("Stop", "stop"), ("Notification", "notify")):
        entries = hooks.setdefault(event, [])
        if not _has_ours(entries):
            entries.append({"hooks": [{"type": "command", "command": hook_command(route), "timeout": 5}]})
            changed.append(event)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return "Hooks instalados: " + ", ".join(changed) if changed else "Hooks já estavam instalados."


def uninstall(path: Path | None = None) -> str:
    path = path or settings_path()
    if not path.exists():
        return "Nada para remover."
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    hooks = data.get("hooks", {})
    for event in ("Stop", "Notification"):
        entries = [e for e in hooks.get(event, []) if not _has_ours([e])]
        if entries:
            hooks[event] = entries
        else:
            hooks.pop(event, None)
    if not hooks:
        data.pop("hooks", None)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return "Hooks removidos."


def is_installed(path: Path | None = None) -> bool:
    path = path or settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
        return _has_ours(data.get("hooks", {}).get("Stop"))
    except Exception:
        return False
