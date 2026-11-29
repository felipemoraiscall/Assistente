"""Transcrição local com faster-whisper (GPU se disponível, senão CPU)."""
import logging
import os
import sys
from pathlib import Path

from config import models_dir

log = logging.getLogger(__name__)


def _add_cuda_dll_dirs():
    """No Windows, deixa o ctranslate2 achar cuBLAS/cuDNN (pacotes pip nvidia-* ou pasta 'cuda' ao lado do exe)."""
    if os.name != "nt":
        return
    roots = [Path(sys.executable).parent / "cuda", Path(getattr(sys, "_MEIPASS", "")) / "cuda"]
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
                except Exception:
                    pass


class Transcriber:
    def __init__(self, cfg):
        self.cfg = cfg
        self._models = {}
        _add_cuda_dll_dirs()
        self.device = self._pick_device()

    def _pick_device(self):
        pref = self.cfg["whisper_device"]
        if pref in ("cuda", "cpu"):
            return pref
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                return "cuda"
        except Exception:
            pass
        return "cpu"

    def _model(self, name):
        if name not in self._models:
            from faster_whisper import WhisperModel
            log.info("Carregando Whisper %s em %s", name, self.device)
            try:
                self._models[name] = WhisperModel(name, device=self.device, compute_type="int8",
                                                  download_root=str(models_dir() / "whisper"))
            except Exception as e:
                if self.device == "cuda":
                    log.warning("GPU falhou (%s); usando CPU", e)
                    self.device = "cpu"
                    self._models.clear()
                    return self._model(name)
                raise
        return self._models[name]

    def warmup(self):
        self._model(self.cfg["whisper_wake_model"])
        self._model(self.cfg["whisper_model"])

    def transcribe(self, audio, accurate=False) -> str:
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
