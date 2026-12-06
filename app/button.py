"""Botão flutuante (sempre por cima, arrastável) e captura do texto selecionado.

Só ctypes (sem pywin32), para funcionar com o instalador já existente.
O botão não rouba o foco: ao clicar, a janela onde o texto está selecionado continua ativa,
então dá para mandar Ctrl+C para ela e ler o que veio.
"""
import ctypes
import logging
import threading
import time
from ctypes import wintypes as wt

import pyperclip

log = logging.getLogger(__name__)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x4, 0x10
WM_DESTROY, WM_PAINT, WM_CLOSE, WM_NULL = 0x2, 0xF, 0x10, 0x0
WM_MOUSEACTIVATE, WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONUP = 0x21, 0x200, 0x201, 0x202, 0x205
WM_HOTKEY = 0x312
MA_NOACTIVATE = 3
IDC_HAND = 32649
MF_STRING, MF_SEPARATOR = 0x0, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
DT_CENTER, DT_VCENTER, DT_SINGLELINE = 0x1, 0x4, 0x20
TRANSPARENT = 1
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
KEYEVENTF_KEYUP = 0x2
HOTKEY_ID = 1
MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x2, 0x4, 0x4000
ICON_PLAY, ICON_STOP = "", ""  # Segoe MDL2 Assets: alto-falante / parar
COLORS = {"idle": (217, 119, 87), "busy": (210, 153, 34), "speaking": (56, 139, 253)}


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT), ("fRestore", wt.BOOL),
                ("fIncUpdate", wt.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class LOGFONTW(ctypes.Structure):
    _fields_ = [("lfHeight", wt.LONG), ("lfWidth", wt.LONG), ("lfEscapement", wt.LONG),
                ("lfOrientation", wt.LONG), ("lfWeight", wt.LONG), ("lfItalic", wt.BYTE),
                ("lfUnderline", wt.BYTE), ("lfStrikeOut", wt.BYTE), ("lfCharSet", wt.BYTE),
                ("lfOutPrecision", wt.BYTE), ("lfClipPrecision", wt.BYTE), ("lfQuality", wt.BYTE),
                ("lfPitchAndFamily", wt.BYTE), ("lfFaceName", wt.WCHAR * 32)]


def _sig(dll, name, res, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = res, list(args)
    return f


_sig(user32, "DefWindowProcW", LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_sig(user32, "RegisterClassW", wt.ATOM, ctypes.POINTER(WNDCLASSW))
_sig(user32, "CreateWindowExW", wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
     ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
_sig(user32, "LoadCursorW", wt.HANDLE, wt.HINSTANCE, wt.LPVOID)
_sig(user32, "SetWindowRgn", ctypes.c_int, wt.HWND, wt.HRGN, wt.BOOL)
_sig(user32, "ShowWindow", wt.BOOL, wt.HWND, ctypes.c_int)
_sig(user32, "InvalidateRect", wt.BOOL, wt.HWND, wt.LPVOID, wt.BOOL)
_sig(user32, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_sig(user32, "GetMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
_sig(user32, "TranslateMessage", wt.BOOL, ctypes.POINTER(wt.MSG))
_sig(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(wt.MSG))
_sig(user32, "BeginPaint", wt.HDC, wt.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(user32, "EndPaint", wt.BOOL, wt.HWND, ctypes.POINTER(PAINTSTRUCT))
_sig(user32, "GetClientRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
_sig(user32, "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT))
_sig(user32, "FillRect", ctypes.c_int, wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH)
_sig(user32, "DrawTextW", ctypes.c_int, wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT)
_sig(user32, "SetCapture", wt.HWND, wt.HWND)
_sig(user32, "ReleaseCapture", wt.BOOL)
_sig(user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT))
_sig(user32, "SetWindowPos", wt.BOOL, wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, wt.UINT)
_sig(user32, "RegisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int, wt.UINT, wt.UINT)
_sig(user32, "UnregisterHotKey", wt.BOOL, wt.HWND, ctypes.c_int)
_sig(user32, "DestroyWindow", wt.BOOL, wt.HWND)
_sig(user32, "PostQuitMessage", None, ctypes.c_int)
_sig(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
_sig(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
_sig(user32, "keybd_event", None, wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t)
_sig(user32, "GetClipboardSequenceNumber", wt.DWORD)
_sig(user32, "CreatePopupMenu", wt.HMENU)
_sig(user32, "AppendMenuW", wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR)
_sig(user32, "TrackPopupMenu", ctypes.c_int, wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     wt.HWND, wt.LPVOID)
_sig(user32, "DestroyMenu", wt.BOOL, wt.HMENU)
_sig(user32, "SetForegroundWindow", wt.BOOL, wt.HWND)
_sig(gdi32, "CreateEllipticRgn", wt.HRGN, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
_sig(gdi32, "CreateSolidBrush", wt.HBRUSH, wt.COLORREF)
_sig(gdi32, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
_sig(gdi32, "SetBkMode", ctypes.c_int, wt.HDC, ctypes.c_int)
_sig(gdi32, "SetTextColor", wt.COLORREF, wt.HDC, wt.COLORREF)
_sig(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
_sig(gdi32, "CreateFontIndirectW", wt.HFONT, ctypes.POINTER(LOGFONTW))
_sig(kernel32, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)


def _rgb(c):
    return c[0] | (c[1] << 8) | (c[2] << 16)


def _cursor():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _win_pos(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top


# ---------------------------------------------------------------- captura do texto
def _wait_modifiers_released(timeout=1.5):
    end = time.time() + timeout
    while time.time() < end:
        if not any(user32.GetAsyncKeyState(k) & 0x8000 for k in (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN)):
            return
        time.sleep(0.03)


def _send_ctrl_c():
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(ord("C"), 0, 0, 0)
    user32.keybd_event(ord("C"), 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def grab_text() -> tuple[str, str]:
    """Copia a seleção da janela ativa. Sem seleção, usa o que já estava copiado.

    Retorna (texto, origem): origem "selecao" ou "copiado".
    """
    _wait_modifiers_released()
    seq = user32.GetClipboardSequenceNumber()
    _send_ctrl_c()
    for _ in range(20):
        time.sleep(0.05)
        if user32.GetClipboardSequenceNumber() != seq:
            time.sleep(0.05)  # dá tempo do app terminar de gravar
            break
    changed = user32.GetClipboardSequenceNumber() != seq
    text = ""
    for _ in range(3):  # a área de transferência pode estar travada por um instante
        try:
            text = pyperclip.paste() or ""
            break
        except Exception as e:
            log.warning("Não li a área de transferência: %s", e)
            time.sleep(0.1)
    return text.strip(), "selecao" if changed else "copiado"


# ---------------------------------------------------------------- botão
class FloatingButton:
    def __init__(self, cfg, on_click, on_menu, size=54):
        self.cfg = cfg
        self.on_click = on_click
        self.on_menu = on_menu  # on_menu(hwnd): menu do botão direito (roda na thread do botão)
        self.size = size
        self.state = "idle"
        self.hwnd = None
        self._drag = None
        self._font = None
        self._proc = WNDPROC(self._wndproc)  # manter referência (senão o GC derruba o callback)
        self.ready = threading.Event()

    # ---------- API (pode ser chamada de qualquer thread)
    def start(self):
        threading.Thread(target=self._run, daemon=True, name="botao").start()

    def set_state(self, state):
        if state != self.state:
            self.state = state
            if self.hwnd:
                user32.InvalidateRect(self.hwnd, None, True)

    def set_visible(self, visible: bool):
        if self.hwnd:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)

    def close(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    # ---------- janela
    def _initial_pos(self):
        pos = self.cfg["button_pos"]
        if isinstance(pos, list) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
            vx, vy, vw, vh = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            if vx <= x <= vx + vw - self.size and vy <= y <= vy + vh - self.size:
                return x, y
        return user32.GetSystemMetrics(0) - self.size - 24, user32.GetSystemMetrics(1) // 2

    def _run(self):
        try:
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND))
            wc.lpszClassName = "ClaudinhoBotao"
            user32.RegisterClassW(ctypes.byref(wc))
            x, y = self._initial_pos()
            self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                                               "ClaudinhoBotao", "Claudinho", WS_POPUP,
                                               x, y, self.size, self.size, None, None, hinst, None)
            if not self.hwnd:
                raise OSError(f"CreateWindowEx falhou ({ctypes.get_last_error()})")
            user32.SetWindowRgn(self.hwnd, gdi32.CreateEllipticRgn(0, 0, self.size + 1, self.size + 1), True)
            lf = LOGFONTW()
            lf.lfHeight = -int(self.size * 0.45)
            lf.lfQuality = 5  # ClearType
            lf.lfFaceName = "Segoe MDL2 Assets"
            self._font = gdi32.CreateFontIndirectW(ctypes.byref(lf))
            if not user32.RegisterHotKey(self.hwnd, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("L")):
                log.warning("Atalho Ctrl+Shift+L já está em uso por outro programa.")
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if self.cfg["show_button"] else SW_HIDE)
            log.info("Botão flutuante em %s,%s", x, y)
        except Exception:
            log.exception("Botão flutuante falhou")
            self.ready.set()
            return
        self.ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _paint(self, hwnd):
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            rect = wt.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rect))
            brush = gdi32.CreateSolidBrush(_rgb(COLORS.get(self.state, COLORS["idle"])))
            user32.FillRect(hdc, ctypes.byref(rect), brush)
            gdi32.DeleteObject(brush)
            gdi32.SetBkMode(hdc, TRANSPARENT)
            gdi32.SetTextColor(hdc, _rgb((255, 255, 255)))
            old = gdi32.SelectObject(hdc, self._font)
            glyph = ICON_STOP if self.state in ("speaking", "busy") else ICON_PLAY
            user32.DrawTextW(hdc, glyph, -1, ctypes.byref(rect), DT_CENTER | DT_VCENTER | DT_SINGLELINE)
            gdi32.SelectObject(hdc, old)
        finally:
            user32.EndPaint(hwnd, ctypes.byref(ps))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                self._paint(hwnd)
                return 0
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_LBUTTONDOWN:
                user32.SetCapture(hwnd)
                self._drag = {"start": _cursor(), "win": _win_pos(hwnd), "moved": False}
                return 0
            if msg == WM_MOUSEMOVE and self._drag:
                cx, cy = _cursor()
                sx, sy = self._drag["start"]
                if self._drag["moved"] or abs(cx - sx) + abs(cy - sy) > 5:
                    self._drag["moved"] = True
                    wx, wy = self._drag["win"]
                    user32.SetWindowPos(hwnd, None, wx + cx - sx, wy + cy - sy, 0, 0,
                                        SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                return 0
            if msg == WM_LBUTTONUP:
                drag, self._drag = self._drag, None
                user32.ReleaseCapture()
                if drag and drag["moved"]:
                    self.cfg["button_pos"] = list(_win_pos(hwnd))
                elif drag:
                    threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if msg == WM_HOTKEY and wparam == HOTKEY_ID:
                threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if msg == WM_RBUTTONUP:
                self.on_menu(hwnd)
                return 0
            if msg == WM_CLOSE:
                user32.UnregisterHotKey(hwnd, HOTKEY_ID)
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            log.exception("Erro no botão (msg %s)", msg)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def popup_menu(hwnd, items):
    """items: lista de (rótulo, função) ou None (separador). Mostra no cursor e executa a escolha."""
    menu = user32.CreatePopupMenu()
    for i, it in enumerate(items, start=1):
        if it is None:
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        else:
            user32.AppendMenuW(menu, MF_STRING, i, it[0])
    x, y = _cursor()
    user32.SetForegroundWindow(hwnd)
    cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
    user32.PostMessageW(hwnd, WM_NULL, 0, 0)
    user32.DestroyMenu(menu)
    if cmd and items[cmd - 1]:
        threading.Thread(target=items[cmd - 1][1], daemon=True).start()
