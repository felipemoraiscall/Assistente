"""Envia o comando para o Claude Code.

desktop: cola o texto na janela do Claude Code desktop e aperta Enter (você vê tudo no app).
cli:     roda `claude -p` em segundo plano e devolve a resposta (não aparece no app).
"""
import ctypes
import logging
import shutil
import subprocess
import time

log = logging.getLogger(__name__)


class SendError(Exception):
    pass


# ---------------- desktop (Windows) ----------------
_U32 = None


def _user32():
    """user32 com argtypes de HWND (evita estouro de inteiro em 64 bits)."""
    global _U32
    if _U32 is None:
        import ctypes.wintypes as w
        u = ctypes.windll.user32
        for fn in ("IsWindowVisible", "GetWindowTextLengthW", "IsIconic", "SetForegroundWindow"):
            getattr(u, fn).argtypes = [w.HWND]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        u.GetForegroundWindow.restype = w.HWND
        _U32 = u
    return _U32


def _find_claude_window(process_name: str):
    import ctypes.wintypes
    import psutil
    user32 = _user32()
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            if psutil.Process(pid.value).name().lower() == process_name.lower():
                rect = ctypes.wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                found.append(((rect.right - rect.left) * (rect.bottom - rect.top), hwnd))
        except Exception:
            pass
        return True

    user32.EnumWindows(enum, 0)
    return max(found)[1] if found else None


def _focus(hwnd):
    user32 = _user32()
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # truque do ALT: libera o SetForegroundWindow
    user32.keybd_event(0x12, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    time.sleep(0.35)
    return user32.GetForegroundWindow() == hwnd


def _key(vk, up=False):
    ctypes.windll.user32.keybd_event(vk, 0, 2 if up else 0, 0)


def _ctrl_v():
    _key(0x11); _key(0x56); _key(0x56, True); _key(0x11, True)


def send_desktop(text: str, cfg):
    import pyperclip
    hwnd = _find_claude_window(cfg["desktop_process"])
    if not hwnd:
        raise SendError("Não achei a janela do Claude. Ele está aberto?")
    prev = _user32().GetForegroundWindow()
    try:
        old_clip = pyperclip.paste()
    except Exception:
        old_clip = None
    pyperclip.copy(text)
    if not _focus(hwnd):
        raise SendError("Não consegui trazer a janela do Claude para frente.")
    _ctrl_v()
    time.sleep(0.15)
    if cfg["desktop_auto_enter"]:
        _key(0x0D); _key(0x0D, True)
    time.sleep(0.3)
    if old_clip is not None:
        try:
            pyperclip.copy(old_clip)
        except Exception:
            pass
    if cfg["desktop_return_focus"] and prev:
        _focus(prev)


# ---------------- cli ----------------
def send_cli(text: str, cfg) -> str:
    exe = shutil.which("claude") or shutil.which("claude.cmd")
    if not exe:
        raise SendError("Comando 'claude' não encontrado no PATH.")
    cmd = [exe, "-p", text, "--output-format", "text", *cfg["cli_extra_args"]]
    flags = 0x08000000 if hasattr(subprocess, "STARTUPINFO") else 0  # CREATE_NO_WINDOW
    r = subprocess.run(cmd, cwd=cfg["cli_workdir"], capture_output=True, text=True,
                       encoding="utf-8", errors="ignore", timeout=900, creationflags=flags)
    if r.returncode != 0:
        raise SendError(r.stderr.strip()[:300] or "Claude retornou erro.")
    return r.stdout.strip()
