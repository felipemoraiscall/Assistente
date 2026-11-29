"""Transcrição local com faster-whisper (GPU se disponível, senão CPU)."""
import logging
import os
import sys
import threading
from pathlib import Path

from config import models_dir

log = logging.getLogger(__name__)


def _add_cuda_dll_dirs():
    """No Windows, deixa o ctranslate2 achar cuBLAS/cuDNN (pacotes pip nvidia-* ou pasta 'cuda' ao lado do exe)."""
    if os.name != "nt":
        return
    mei = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    roots = [Path(sys.executable).parent / "cuda", mei / "cuda", mei / "nvidia"]
    for sp in sys.path:
        roots.append(Path(sp) / "nvidia")
    for root in roots:
        if not root.is_dir():
            continue
        for bin_dir in [root, *root.glob("*/bin")]:
            if any(bin_dir.glob("*.dll")):
                try:
                    os.add_dll_directory(str(bin_dir))
                    os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
                    log.info("DLLs CUDA: %s", bin_dir)
                except Exception:
                    pass


def _driver_info() -> str:
    """Versão de CUDA que o driver NVIDIA suporta (o Whisper precisa de 12.x)."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        lib = ctypes.WinDLL("nvcuda.dll")
        v = ctypes.c_int()
        lib.cuDriverGetVersion(ctypes.byref(v))
        major, minor = v.value // 1000, (v.value % 1000) // 10
        if major < 12:
            return f"O driver NVIDIA suporta CUDA {major}.{minor}, mas precisa de 12. Atualize o driver da NVIDIA."
        return f"Driver CUDA {major}.{minor} parece ok; talvez você tenha instalado a versão CPU."
    except OSError:
        return "Driver da NVIDIA não encontrado (instale/atualize o driver)."
    except Exception as e:
        return f"({e})"


SIZES_MB = {"tiny": 75, "base": 145, "small": 484, "medium": 1530, "large-v3": 3100, "turbo": 1620}


def _dir_mb(p: Path) -> float:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 1e6 if p.exists() else 0.0


class Transcriber:
    def __init__(self, cfg, progress=lambda text: None):
        self.cfg = cfg
        self.progress = progress
        self.lock = threading.Lock()   # uma transcrição por vez (GPU pequena)
        self._models = {}
        self.gpu_reason = ""
        _add_cuda_dll_dirs()
        self.device = self._pick_device()

    def _pick_device(self):
        pref = self.cfg["whisper_device"]
        if pref in ("cuda", "cpu"):
            return pref
        try:
            import ctranslate2
            n = ctranslate2.get_cuda_device_count()
            log.info("ctranslate2 %s, GPUs CUDA visíveis: %s", ctranslate2.__version__, n)
            if n > 0:
                return "cuda"
            self.gpu_reason = "nenhuma GPU CUDA visível. " + _driver_info()
        except Exception as e:
            log.warning("Checagem de GPU falhou: %s", e)
            self.gpu_reason = str(e)
        return "cpu"

    def _is_downloaded(self, name):
        root = models_dir() / "whisper"
        return any(root.glob(f"models--*faster-whisper-{name}/snapshots/*/model.bin"))

    def _model(self, name):
        if name not in self._models:
            from faster_whisper import WhisperModel
            log.info("Carregando Whisper %s em %s", name, self.device)
            watcher = None
            if not self._is_downloaded(name):
                watcher = threading.Event()
                threading.Thread(target=self._watch_download, args=(name, watcher), daemon=True).start()
            try:
                self._models[name] = WhisperModel(name, device=self.device, compute_type="int8",
                                                  download_root=str(models_dir() / "whisper"))
            except Exception as e:
                if self.device == "cuda":
                    log.warning("GPU falhou (%s); usando CPU", e)
                    self.gpu_reason = str(e)
                    self.device = "cpu"
                    self._models.clear()
                    return self._model(name)
                raise
            finally:
                if watcher:
                    watcher.set()
        return self._models[name]

    def _watch_download(self, name, done: threading.Event):
        total = SIZES_MB.get(name, 500)
        root = models_dir() / "whisper"
        start = _dir_mb(root)
        while not done.wait(1.5):
            got = _dir_mb(root) - start
            pct = min(99, int(got * 100 / total))
            self.progress(f"baixando transcrição ({name}) {pct}% de ~{total} MB")
        self.progress(None)

    def reload(self):
        """Troca GPU/CPU: descarta os modelos e carrega de novo."""
        with self.lock:
            self._models.clear()
            self.gpu_reason = ""
            self.device = self._pick_device()
            self.warmup()

    def warmup(self):
        self._model(self.cfg["whisper_wake_model"])
        self._model(self.cfg["whisper_model"])

    def transcribe(self, audio, accurate=False) -> str:
        with self.lock:
            return self._transcribe(audio, accurate)

    def _transcribe(self, audio, accurate) -> str:
        name = self.cfg["whisper_model"] if accurate else self.cfg["whisper_wake_model"]
        model = self._model(name)
        kwargs = dict(language=self.cfg["language"], beam_size=5 if accurate else 1,
                      vad_filter=False, condition_on_previous_text=False)
        # Viés para "Claudinho" só na 2ª passada: na 1ª evitaria falsos positivos.
        if accurate:
            try:
                segs, _ = model.transcribe(audio, hotwords="Claudinho", **kwargs)
            except TypeError:  # versões antigas sem hotwords
                segs, _ = model.transcribe(audio, initial_prompt="Claudinho.", **kwargs)
        else:
            segs, _ = model.transcribe(audio, **kwargs)
        text = " ".join(s.text.strip() for s in segs).strip()
        return text
