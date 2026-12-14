"""Placas de vídeo: lista as instaladas (DXGI) e aplica a escolha à janela do escritório.

Num notebook com duas placas (ex.: Intel + GTX), o Windows usa a integrada por padrão.
Para usar a escolhida:
  1. grava a preferência de placa do Windows (Configurações > Sistema > Tela > Elementos gráficos)
     para o navegador que abre a janela do escritório: HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences;
  2. passa ao navegador --use-adapter-luid=<placa> (WebGL/desenho) e
     --use-webgpu-power-preference=force-high-performance|force-low-power (WebGPU).
Processador (CPU): o navegador abre com --disable-gpu.
Só ctypes (sem dependências novas), para chegar pela atualização leve.
"""
import ctypes
import logging
import sys

log = logging.getLogger(__name__)

PREF_KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
VENDORS = {0x10DE: "NVIDIA", 0x1002: "AMD", 0x1022: "AMD", 0x8086: "Intel", 0x1414: "Microsoft"}
DXGI_ADAPTER_FLAG_SOFTWARE = 2


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]


class DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint), ("DeviceId", ctypes.c_uint),
                ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint),
                ("DedicatedVideoMemory", ctypes.c_size_t), ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t), ("AdapterLuid", LUID), ("Flags", ctypes.c_uint)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


# IID_IDXGIFactory1 = {770aae78-f26f-4dba-a829-253c83d1b387}
IID_IDXGIFactory1 = GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))


def _vcall(obj, index, restype, *argtypes):
    """Chama o método `index` da vtable de um objeto COM."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtbl[index])


def _release(obj):
    if obj:
        _vcall(obj, 2, ctypes.c_ulong)(obj)


def classify(vendor_id: int, dedicated_mb: int) -> str:
    if vendor_id in (0x10DE,) or (vendor_id in (0x1002, 0x1022) and dedicated_mb >= 512):
        return "dedicada"
    return "integrada"


def list_adapters(include_software: bool = False) -> list[dict]:
    """[{name, vendor, kind ('dedicada'|'integrada'), vram_mb, luid ('HIGH,LOW' decimal)}] — sem a placa de software."""
    if sys.platform != "win32":
        return []
    out = []
    factory = ctypes.c_void_p()
    try:
        dxgi = ctypes.WinDLL("dxgi")
        hr = dxgi.CreateDXGIFactory1(ctypes.byref(IID_IDXGIFactory1), ctypes.byref(factory))
        if hr != 0:
            raise OSError(f"CreateDXGIFactory1 0x{hr & 0xFFFFFFFF:08x}")
        enum1 = _vcall(factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
        i = 0
        while True:
            ad = ctypes.c_void_p()
            if enum1(factory, i, ctypes.byref(ad)) != 0:  # DXGI_ERROR_NOT_FOUND = fim
                break
            try:
                desc = DXGI_ADAPTER_DESC1()
                if _vcall(ad, 10, ctypes.c_long, ctypes.POINTER(DXGI_ADAPTER_DESC1))(ad, ctypes.byref(desc)) == 0:
                    if include_software or (not desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE and desc.VendorId != 0x1414):
                        vram = desc.DedicatedVideoMemory // (1024 * 1024)
                        luid = f"{desc.AdapterLuid.HighPart},{desc.AdapterLuid.LowPart}"  # formato do Chromium
                        if not any(a["luid"] == luid for a in out):
                            out.append({"name": desc.Description.strip(), "vendor": VENDORS.get(desc.VendorId, hex(desc.VendorId)),
                                        "kind": classify(desc.VendorId, vram), "vram_mb": vram, "luid": luid})
            finally:
                _release(ad)
            i += 1
    except Exception as e:
        log.warning("Não consegui listar as placas de vídeo: %s", e)
    finally:
        _release(factory)
    log.info("Placas: %s", out)
    return out


def find(choice: str, adapters: list[dict]) -> dict | None:
    """choice = nome da placa, 'cpu' ou 'auto'. 'auto' = a dedicada, se houver."""
    if choice == "cpu" or not adapters:
        return None
    for a in adapters:
        if a["name"] == choice:
            return a
    dedicated = [a for a in adapters if a["kind"] == "dedicada"]
    return (dedicated or adapters)[0]


def set_windows_preference(exe: str, adapter: dict | None):
    """Grava a preferência de placa do Windows para `exe` (2 = alto desempenho, 1 = economia)."""
    if sys.platform != "win32" or not exe:
        return
    import winreg
    value = "GpuPreference=0;" if adapter is None else (
        "GpuPreference=2;" if adapter["kind"] == "dedicada" else "GpuPreference=1;")
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, PREF_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, exe, 0, winreg.REG_SZ, value)
    except OSError as e:
        log.warning("Não gravei a preferência de placa: %s", e)


def browser_flags(choice: str, adapters: list[dict]) -> list[str]:
    a = find(choice, adapters)
    if choice == "cpu" or a is None:
        return ["--disable-gpu"]
    power = "force-high-performance" if a["kind"] == "dedicada" else "force-low-power"
    return [f"--use-adapter-luid={a['luid']}", f"--use-webgpu-power-preference={power}",
            "--enable-unsafe-webgpu", "--ignore-gpu-blocklist"]


def label(choice: str, adapters: list[dict]) -> str:
    """Texto curto da placa efetiva (vai para o escritório e para o menu)."""
    a = find(choice, adapters)
    return "Processador (CPU)" if a is None else a["name"]
