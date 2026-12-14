"""Abre o escritório (mesa de operações) numa janela de aplicativo.

- Página: baixa a mais nova do GitHub; sem internet, usa a cópia que veio com o app.
- Servida em http://127.0.0.1:<porta>/escritorio/ pelo servidor local do app (file:// manda
  Origin null e o Ollama local recusa; 127.0.0.1 com porta é aceito por padrão).
- Janela: Edge (vem no Windows) ou Chrome em modo --app — sem barra de endereço nem abas,
  com perfil próprio, para abrir um processo separado com a placa de vídeo escolhida.
- Sem Edge/Chrome: abre no navegador padrão.
"""
import logging
import os
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

import gpu
import proxy
from config import HOOK_PORT
from updater import REPO

log = logging.getLogger(__name__)

PAGE = "mesa-ao-vivo.html"
ROUTE = f"/escritorio/{PAGE}"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/main/app/escritorio/{PAGE}"


def data_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Claudinho"


def bundled() -> Path:
    return Path(__file__).resolve().parent / "escritorio" / PAGE


def cache_path() -> Path:
    d = data_root() / "escritorio"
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


def find_browser() -> str | None:
    """Edge primeiro (vem com o Windows), depois Chrome."""
    if os.name != "nt":
        return None
    cands = []
    try:
        import winreg
        for exe in ("msedge.exe", "chrome.exe"):
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                        cands.append(winreg.QueryValue(k, None))
                except OSError:
                    pass
    except Exception:
        pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    for c in cands:
        c = (c or "").strip('"')
        if c and os.path.isfile(c):
            return c
    return None


class Panel:
    """Para o servidor local: entrega a página do escritório e a ponte /api/ (proxy.py)."""

    def __init__(self):
        self.path = None
        self.status = {}  # o main preenche: versão, placa...

    def handle(self, method, raw_path, body, headers, raw=b""):
        res = proxy.handle(method, raw_path, headers, raw, self.status)
        if res is not None:
            return res
        if method != "GET" or raw_path.split("?")[0] not in (ROUTE, "/escritorio/", "/escritorio"):
            return None
        p = self.path or page_path()
        self.path = p
        return 200, "text/html; charset=utf-8", p.read_bytes()


PANEL = Panel()


def page_url(choice: str, adapters: list[dict], port: int = HOOK_PORT) -> str:
    a = gpu.find(choice, adapters)
    q = urllib.parse.urlencode({"ark_gpu": "cpu" if a is None else "gpu", "ark_gpu_name": gpu.label(choice, adapters),
                                "ark_gpu_kind": "" if a is None else a["kind"]})
    return f"http://127.0.0.1:{port}{ROUTE}?{q}"


def app_command(browser: str, url: str, choice: str, adapters: list[dict]) -> list[str]:
    slug = re.sub(r"[^a-z0-9]+", "-", (choice or "auto").lower()).strip("-")[:40] or "auto"
    profile = data_root() / "janela" / slug  # um perfil por placa: o navegador abre um processo novo com ela
    return [browser, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1500,900",
            "--no-first-run", "--no-default-browser-check", "--disable-features=msEdgeStartupBoost",
            *gpu.browser_flags(choice, adapters)]


def open_office(choice: str = "auto", adapters: list[dict] | None = None) -> Path:
    adapters = gpu.list_adapters() if adapters is None else adapters
    p = page_path()
    PANEL.path = p  # o servidor local passa a entregar esta versão
    url = page_url(choice, adapters)
    browser = find_browser()
    if browser:
        gpu.set_windows_preference(browser, gpu.find(choice, adapters))
        cmd = app_command(browser, url, choice, adapters)
        log.info("Abrindo escritório: %s", cmd)
        subprocess.Popen(cmd, close_fds=True)
        return p
    log.info("Sem Edge/Chrome; abrindo no navegador padrão: %s", url)
    if hasattr(os, "startfile"):
        os.startfile(url)
    else:
        subprocess.Popen(["xdg-open", url])
    return p
