"""Captura do microfone e corte em falas (VAD)."""
import collections
import logging
import queue
import threading
import time

import numpy as np
import sounddevice as sd
import webrtcvad

log = logging.getLogger(__name__)

SR = 16000
FRAME_MS = 30
FRAME = SR * FRAME_MS // 1000  # 480 amostras


class Listener:
    """Ouve continuamente e entrega cada fala (np.float32, 16 kHz) em `segments`."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.segments: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=20)
        # fala ainda em andamento (a cada ~1,2 s): permite transcrever enquanto você fala
        self.partials: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=1)
        self._frames: "queue.Queue[bytes]" = queue.Queue(maxsize=500)
        self._stream = None
        self._thread = None
        self._running = False
        self.paused = threading.Event()   # setado = descarta áudio (ex.: enquanto fala)
        self.lenient = threading.Event()  # setado = esperando resposta curta ("sim"): detecção mais sensível
        self.level = 0.0

    # ---- controle
    def start(self):
        if self._running:
            return
        self._running = True
        self._stream = sd.RawInputStream(samplerate=SR, blocksize=FRAME, dtype="int16", channels=1,
                                         device=self.cfg["mic_device"], callback=self._cb)
        self._stream.start()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="vad")
        self._thread.start()
        log.info("Microfone ligado")

    def stop(self):
        self._running = False
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        log.info("Microfone desligado")

    def flush(self):
        for q in (self._frames, self.segments, self.partials):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

    def next_segment(self, timeout: float):
        try:
            return self.segments.get(timeout=timeout)
        except queue.Empty:
            return None

    # ---- internos
    def _cb(self, indata, frames, t, status):
        if self.paused.is_set():
            return
        try:
            self._frames.put_nowait(bytes(indata))
        except queue.Full:
            pass

    def _loop(self):
        vad_normal = webrtcvad.Vad(int(self.cfg["vad_aggressiveness"]))
        vad_soft = webrtcvad.Vad(1)
        pre = collections.deque(maxlen=10)        # 300 ms antes da fala
        window = collections.deque(maxlen=10)     # decide início
        voiced: list[bytes] = []
        in_speech = False
        silence = 0
        while self._running:
            try:
                f = self._frames.get(timeout=0.5)
            except queue.Empty:
                continue
            if len(f) != FRAME * 2:
                continue
            soft = self.lenient.is_set()
            is_sp = (vad_soft if soft else vad_normal).is_speech(f, SR)
            if not in_speech:
                pre.append(f)
                window.append(is_sp)
                if len(window) == window.maxlen and sum(window) >= (4 if soft else 7):
                    in_speech = True
                    voiced = list(pre)
                    silence = 0
                    window.clear()
            else:
                voiced.append(f)
                silence = 0 if is_sp else silence + FRAME_MS
                if len(voiced) % 40 == 0 and silence < 300:  # ~1,2 s
                    self._put_latest(self.partials, self._to_float(voiced))
                too_long = len(voiced) * FRAME_MS > 15000
                if silence >= int(self.cfg["silence_ms"]) or too_long:
                    in_speech = False
                    pre.clear()
                    if len(voiced) * FRAME_MS >= 400:
                        try:
                            self.segments.put_nowait(self._to_float(voiced))
                        except queue.Full:
                            pass
                    voiced = []

    @staticmethod
    def _to_float(frames):
        return np.frombuffer(b"".join(frames), dtype=np.int16).astype(np.float32) / 32768.0

    @staticmethod
    def _put_latest(q, item):
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(item)
        except queue.Full:
            pass


def beep(freq=880, ms=120, volume=0.25):
    t = np.linspace(0, ms / 1000, int(22050 * ms / 1000), False)
    tone = (np.sin(2 * np.pi * freq * t) * volume).astype(np.float32)
    fade = min(len(tone) // 4, 300)
    tone[:fade] *= np.linspace(0, 1, fade)
    tone[-fade:] *= np.linspace(1, 0, fade)
    try:
        sd.play(tone, 22050, blocking=True)
    except Exception:
        pass
    time.sleep(0.02)
