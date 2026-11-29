"""Ponto de entrada do .exe.

O instalador traz as dependências pesadas (Whisper, Piper, CUDA...) e uma cópia do código.
Atualizações leves ficam em %LOCALAPPDATA%\\Claudinho\\code\\<versão>; o launcher usa a mais nova.
"""
import os
import sys
import traceback
from pathlib import Path

BASE_VERSION = 2  # suba quando mudar dependências (requirements, build) -> exige instalador novo


def _deps():  # nunca roda: só para o PyInstaller incluir as dependências do código
    import ctypes.wintypes  # noqa: F401
    import http.server  # noqa: F401
    import logging.handlers  # noqa: F401
    import queue  # noqa: F401
    import random  # noqa: F401
    import unicodedata  # noqa: F401
    import urllib.request  # noqa: F401
    import wave  # noqa: F401
    import winreg  # noqa: F401
    import zipfile  # noqa: F401

    import ctranslate2  # noqa: F401
    import faster_whisper  # noqa: F401
    import numpy  # noqa: F401
    import piper  # noqa: F401
    import psutil  # noqa: F401
    import pyperclip  # noqa: F401
    import pystray  # noqa: F401
    import pythoncom  # noqa: F401
    import rapidfuzz  # noqa: F401
    import requests  # noqa: F401
    import sounddevice  # noqa: F401
    import webrtcvad  # noqa: F401
    import win32com.client  # noqa: F401
    from PIL import Image, ImageDraw  # noqa: F401


def _ver(d: Path) -> tuple:
    try:
        return tuple(int(x) for x in (d / "VERSION").read_text().strip().split("."))
    except Exception:
        return (0,)


def candidates() -> list[Path]:
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    bundled = here / "app"
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Claudinho" / "code"
    found = []
    if root.is_dir():
        found = [d for d in root.iterdir()
                 if (d / "main.py").exists() and not (d / "BAD").exists() and _ver(d) > _ver(bundled)]
    found.sort(key=_ver, reverse=True)
    return found + [bundled]


def run():
    os.environ["CLAUDINHO_BASE"] = str(BASE_VERSION)
    dirs = candidates()
    for i, d in enumerate(dirs):
        sys.path.insert(0, str(d))
        try:
            import main  # noqa: PLC0415
        except Exception:
            # atualização quebrada: marca e volta para a versão anterior
            sys.path.remove(str(d))
            for m in [m for m, mod in list(sys.modules.items())
                      if getattr(mod, "__file__", "") and str(d) in str(getattr(mod, "__file__", ""))]:
                del sys.modules[m]
            if i + 1 < len(dirs):
                (d / "BAD").write_text(traceback.format_exc(), encoding="utf-8")
                continue
            raise
        main.main()
        return


if __name__ == "__main__":
    run()
