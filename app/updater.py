"""Atualização leve: baixa só o código novo (~100 KB) do GitHub, sem reinstalar."""
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)

REPO = "felipemoraiscall/Assistente"
BASE_URL = f"https://github.com/{REPO}/releases/download/code-latest"


def _ver(s: str) -> tuple:
    try:
        return tuple(int(x) for x in s.strip().split("."))
    except Exception:
        return (0,)


def current_version() -> str:
    try:
        return (Path(__file__).resolve().parent / "VERSION").read_text().strip()
    except Exception:
        return "0"


def base_version() -> int:
    """Versão do instalador (dependências). O launcher define CLAUDINHO_BASE."""
    try:
        return int(os.environ.get("CLAUDINHO_BASE", "0"))
    except ValueError:
        return 0


def code_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Claudinho" / "code"


def _get(url, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ARK-Trader-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check() -> dict | None:
    """Retorna as infos da versão nova, ou None se já está atualizado."""
    info = json.loads(_get(f"{BASE_URL}/version.json"))
    if _ver(info["version"]) <= _ver(current_version()):
        return None
    return info


def install(info: dict) -> str:
    """Baixa e extrai. Retorna mensagem para o usuário."""
    if int(info.get("min_base", 0)) > base_version():
        return ("Tem uma versão nova que precisa do instalador completo. "
                f"Baixe em github.com/{REPO}/releases/download/instalador/ARK-Trader-Setup.exe")
    data = _get(f"{BASE_URL}/claudinho-code.zip", timeout=60)
    dest = code_root() / info["version"]
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(tmp)
    if not (tmp / "main.py").exists():
        raise RuntimeError("pacote de atualização inválido")
    shutil.rmtree(dest, ignore_errors=True)
    tmp.replace(dest)
    # guarda só as 2 versões mais novas
    vers = sorted((d for d in code_root().iterdir() if d.is_dir() and not d.name.endswith(".tmp")),
                  key=lambda d: _ver(d.name), reverse=True)
    for old in vers[2:]:
        shutil.rmtree(old, ignore_errors=True)
    return f"Atualizado para a versão {info['version']}."


def restart():
    """Abre de novo o ARK Trader (a nova instância espera esta fechar)."""
    if getattr(sys, "frozen", False):
        args = [sys.executable, "--restarted"]
    else:
        args = [sys.executable, sys.argv[0], "--restarted"]
    flags = 0x00000008 if os.name == "nt" else 0  # DETACHED_PROCESS
    subprocess.Popen(args, close_fds=True, creationflags=flags)
