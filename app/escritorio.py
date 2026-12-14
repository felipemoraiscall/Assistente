"""Abre o escritório (mesa de operações) no navegador padrão.

Tenta baixar a página mais nova do GitHub; sem internet, usa a cópia que veio com o app.
"""
import logging
import os
import urllib.request
from pathlib import Path

from updater import REPO

log = logging.getLogger(__name__)

PAGE = "mesa-ao-vivo.html"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/main/app/escritorio/{PAGE}"


def bundled() -> Path:
    return Path(__file__).resolve().parent / "escritorio" / PAGE


def cache_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    d = base / "Claudinho" / "escritorio"
    d.mkdir(parents=True, exist_ok=True)
    return d / PAGE


def refresh(timeout: float = 5) -> bool:
    """Baixa a página mais nova. Retorna True se conseguiu."""
    try:
        req = urllib.request.Request(RAW_URL, headers={"User-Agent": "ARK-Trader"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if b"<html" not in data[:2000].lower():
            raise ValueError("página inválida")
        tmp = cache_path().with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(cache_path())
        return True
    except Exception as e:
        log.warning("Não baixei o escritório mais novo: %s", e)
        return False


def page_path() -> Path:
    """Página a abrir: a baixada (se existir) ou a embutida."""
    refresh()
    cached = cache_path()
    return cached if cached.exists() and cached.stat().st_size > 0 else bundled()


def open_office() -> Path:
    p = page_path()
    log.info("Abrindo escritório: %s", p)
    # os.startfile abre o .html no navegador padrão (o módulo webbrowser pode não estar no instalador)
    if hasattr(os, "startfile"):
        os.startfile(str(p))
    else:  # fora do Windows (testes)
        import subprocess
        subprocess.Popen(["xdg-open", str(p)])
    return p
