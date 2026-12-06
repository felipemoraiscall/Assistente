"""Voz: Piper (offline, vozes pt-BR baixadas sob demanda) ou vozes do Windows (SAPI)."""
import logging
import os
import queue
import re
import threading
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

from config import models_dir
from textutil import chunk_text

log = logging.getLogger(__name__)

HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
PIPER_VOICES = {
    # id: (caminho no repositório, descrição)
    "pt_BR-faber-medium": ("pt/pt_BR/faber/medium", "Faber (masculina, natural)"),
    "pt_BR-cadu-medium": ("pt/pt_BR/cadu/medium", "Cadu (masculina)"),
    "pt_BR-jeff-medium": ("pt/pt_BR/jeff/medium", "Jeff (masculina)"),
    "pt_BR-edresson-low": ("pt/pt_BR/edresson/low", "Edresson (masculina, leve)"),
    "pt_PT-tugao-medium": ("pt/pt_PT/tugão/medium", "Tugão (português de Portugal)"),
}
# Vozes neurais da Microsoft (as mesmas do "Ler em voz alta" do Edge). Precisam de internet.
EDGE_VOICES = {
    "pt-BR-FranciscaNeural": "Francisca (feminina)",
    "pt-BR-AntonioNeural": "Antonio (masculina)",
    "pt-BR-ThalitaMultilingualNeural": "Thalita (feminina, multilíngue)",
    "pt-PT-RaquelNeural": "Raquel (português de Portugal)",
    "pt-PT-DuarteNeural": "Duarte (português de Portugal)",
}
SAMPLE = "Oi, eu sou o Claudinho. Essa é a minha voz."


def split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def play_mp3(path: Path, stop_event: threading.Event):
    """Toca um mp3 com o MCI do Windows (sem dependências) até acabar ou stop_event."""
    import ctypes
    mci = ctypes.windll.winmm.mciSendStringW
    alias = f"cl{threading.get_ident()}"
    buf = ctypes.create_unicode_buffer(64)
    err = mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
    if err:
        raise RuntimeError(f"MCI open falhou ({err})")
    try:
        mci(f"play {alias}", None, 0, None)
        time.sleep(0.05)
        while not stop_event.is_set():
            if mci(f"status {alias} mode", buf, 64, None) or buf.value not in ("playing", "seeking", "not ready"):
                break
            time.sleep(0.05)
        mci(f"stop {alias}", None, 0, None)
    finally:
        mci(f"close {alias}", None, 0, None)


def piper_dir() -> Path:
    d = models_dir() / "piper"
    d.mkdir(parents=True, exist_ok=True)
    return d


def bundled_dir() -> Path:
    """Vozes que já vêm no instalador."""
    import sys
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "voices"


def voice_path(voice_id: str) -> Path | None:
    for d in (bundled_dir(), piper_dir()):
        p = d / f"{voice_id}.onnx"
        if p.exists() and (d / f"{voice_id}.onnx.json").exists():
            return p
    return None


def download_piper(voice_id: str, progress=lambda text: None) -> Path:
    found = voice_path(voice_id)
    if found:
        return found
    sub, desc = PIPER_VOICES[voice_id]
    name = desc.split(" (")[0]
    for suffix in (".onnx.json", ".onnx"):
        dest = piper_dir() / f"{voice_id}{suffix}"
        if dest.exists() and dest.stat().st_size > 0:
            continue
        url = f"{HF}/{urllib.request.quote(sub)}/{urllib.request.quote(voice_id)}{suffix}?download=true"
        log.info("Baixando voz %s", url)
        tmp = dest.with_suffix(dest.suffix + ".part")
        last = [0.0]

        def hook(blocks, bs, total, _last=last):
            if total > 1_000_000 and time.time() - _last[0] > 1:
                _last[0] = time.time()
                pct = min(99, blocks * bs * 100 // total)
                progress(f"baixando voz {name} {pct}% de {total // 1_000_000} MB")

        try:
            urllib.request.urlretrieve(url, tmp, reporthook=hook)
        finally:
            progress(None)
        tmp.replace(dest)
    return piper_dir() / f"{voice_id}.onnx"


def list_voices() -> list[tuple[str, str]]:
    """[(id, rótulo)] — Piper + vozes instaladas no Windows."""
    out = [(f"edge:{vid}", f"Natural · {desc}") for vid, desc in EDGE_VOICES.items()]
    for vid, (_, desc) in PIPER_VOICES.items():
        mark = "" if voice_path(vid) else " (baixa ao escolher)"
        out.append((f"piper:{vid}", f"Piper · {desc}{mark}"))
    for token_id, name in _sapi_voices():
        out.append((f"sapi:{token_id}", f"Windows · {name}"))
    return out


def _sapi_voices():
    try:
        import win32com.client
        sp = win32com.client.Dispatch("SAPI.SpVoice")
        return [(v.Id, v.GetDescription()) for v in sp.GetVoices()]
    except Exception:
        return []


class Speaker:
    def __init__(self, cfg, progress=lambda text: None, on_error=lambda msg: None):
        self.cfg = cfg
        self.progress = progress
        self.on_error = on_error
        self._piper = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.speaking = threading.Event()
        self._edge_warned = False

    def stop(self):
        self._stop.set()
        try:
            sd.stop()
        except Exception:
            pass

    def say(self, text: str, voice: str | None = None, _keep_stop=False):
        """Fala bloqueando até terminar (ou até stop())."""
        voice = voice or self.cfg["voice"]
        if not text.strip():
            return
        with self._lock:
            if not _keep_stop:
                self._stop.clear()
            elif self._stop.is_set():
                return
            self.speaking.set()
            try:
                if voice.startswith("sapi:"):
                    self._say_sapi(text, voice[5:])
                elif voice.startswith("edge:"):
                    try:
                        self._say_edge(text, voice[5:])
                    except Exception as e:
                        if self._stop.is_set():
                            return
                        log.warning("Voz natural indisponível (%s); usando a voz local.", e)
                        if not self._edge_warned:
                            self._edge_warned = True
                            self.on_error("Sem internet para a voz natural. Usando a voz local.")
                        self._say_piper(text, "pt_BR-faber-medium")
                else:
                    self._say_piper(text, voice.split(":", 1)[-1])
            except Exception as e:
                log.exception("Falha ao falar com %s: %s", voice, e)
                self.on_error(f"Não consegui usar a voz escolhida ({e}). Usando a voz do Windows.")
                sapi = [t for t, n in _sapi_voices() if "portug" in n.lower() or "brazil" in n.lower()]
                if sapi and not voice.startswith("sapi:"):
                    self._say_sapi(text, sapi[0])  # voz do Windows como reserva
            finally:
                self.speaking.clear()

    # ---- Piper
    def _load_piper(self, vid):
        if vid not in self._piper:
            from piper import PiperVoice
            self._piper[vid] = PiperVoice.load(str(download_piper(vid, self.progress)))
        return self._piper[vid]

    def _synth_piper(self, voice, text):
        rate = float(self.cfg["speech_rate"] or 1.0)
        try:  # piper-tts >= 1.3
            from piper import SynthesisConfig
            chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=1.0 / rate)))
            audio = np.concatenate([c.audio_int16_array for c in chunks])
            return audio, chunks[0].sample_rate
        except ImportError:  # piper-tts 1.2
            import io
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                voice.synthesize(text, wf, length_scale=1.0 / rate)
            buf.seek(0)
            with wave.open(buf, "rb") as wf:
                return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16), wf.getframerate()

    def _say_piper(self, text, vid):
        voice = self._load_piper(vid)
        # frase a frase: começa a falar rápido e permite interromper
        for sent in split_sentences(text):
            if self._stop.is_set():
                break
            audio, sr = self._synth_piper(voice, sent)
            sd.play(audio, sr)
            sd.wait()

    # ---- Edge (neural, online): sintetiza o próximo trecho enquanto toca o atual
    def _edge_rate(self):
        r = float(self.cfg["speech_rate"] or 1.0)
        return f"{round((r - 1) * 100):+d}%"

    def _edge_synth(self, text, vid, path):
        import asyncio

        import edge_tts
        asyncio.run(edge_tts.Communicate(text, vid, rate=self._edge_rate()).save(str(path)))
        if not path.exists() or path.stat().st_size == 0:
            raise RuntimeError("áudio vazio")

    def _say_edge(self, text, vid):
        import tempfile
        tmpdir = Path(tempfile.gettempdir()) / "claudinho-voz"
        tmpdir.mkdir(exist_ok=True)
        chunks = chunk_text(text)
        q: "queue.Queue" = queue.Queue(maxsize=2)

        def produce():
            try:
                for i, c in enumerate(chunks):
                    if self._stop.is_set():
                        break
                    path = tmpdir / f"{os.getpid()}-{time.time_ns()}-{i}.mp3"
                    self._edge_synth(c, vid, path)
                    q.put(path)
            except Exception as e:
                q.put(e)
            finally:
                q.put(None)

        threading.Thread(target=produce, daemon=True).start()
        played = 0
        while True:
            item = q.get()
            if item is None:
                break
            if isinstance(item, Exception):
                if played == 0:
                    raise item
                log.warning("Voz natural parou no meio: %s", item)
                break
            try:
                if not self._stop.is_set():
                    play_mp3(item, self._stop)
                    played += 1
            finally:
                try:
                    item.unlink()
                except OSError:
                    pass

    # ---- fala enquanto o texto ainda está sendo gerado (resposta do modelo local)
    def say_stream(self, chunks, voice: str | None = None, on_text=lambda t: None):
        """chunks: iterável de pedaços de texto (tokens). Fala cada frase assim que ela fecha."""
        q: "queue.Queue[str | None]" = queue.Queue()

        def produce():
            buf = ""
            try:
                for c in chunks:
                    if self._stop.is_set():
                        break
                    buf += c
                    parts = re.split(r"(?<=[.!?])\s+", buf)
                    for done in parts[:-1]:
                        if done.strip():
                            q.put(done.strip())
                    buf = parts[-1]
                if buf.strip():
                    q.put(buf.strip())
            except Exception as e:
                log.warning("Geração interrompida: %s", e)
            finally:
                q.put(None)

        self._stop.clear()
        threading.Thread(target=produce, daemon=True).start()
        spoken = []
        while True:
            sent = q.get()
            if sent is None or self._stop.is_set():
                break
            spoken.append(sent)
            on_text(sent)
            self.say(sent, voice, _keep_stop=True)
        return " ".join(spoken)

    # ---- SAPI
    def _say_sapi(self, text, token_id):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            sp = win32com.client.Dispatch("SAPI.SpVoice")
            for v in sp.GetVoices():
                if v.Id == token_id:
                    sp.Voice = v
            sp.Rate = int(round((float(self.cfg["speech_rate"] or 1.0) - 1.0) * 10))
            sp.Speak(text, 1)  # assíncrono
            while not sp.WaitUntilDone(100):
                if self._stop.is_set():
                    sp.Speak("", 3)  # purge
                    break
        finally:
            pythoncom.CoUninitialize()
