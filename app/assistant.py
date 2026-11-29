"""Cérebro do Claudinho: ouve, decide, envia e lê as respostas."""
import logging
import threading
import time

import wake
from audio import Listener, beep
from llm import LocalLLM
from sender import SendError, send_cli, send_desktop
from stt import Transcriber
from textutil import clean_for_speech, from_stop_payload, truncate
from tts import Speaker

log = logging.getLogger(__name__)
AWAIT_WINDOW = 30 * 60  # lê respostas até 30 min depois de um comando de voz


class Assistant:
    def __init__(self, cfg, on_state=lambda s: None, notify=lambda msg: None):
        self.cfg = cfg
        self.on_state = on_state
        self.notify = notify
        self.listener = Listener(cfg)
        self.stt = Transcriber(cfg)
        self.llm = LocalLLM(cfg)
        self.speaker = Speaker(cfg)
        self.awaiting_until = 0.0
        self._running = False

    # ------------------------------------------------------------ ciclo
    def start(self):
        self._running = True
        threading.Thread(target=self._boot, daemon=True, name="boot").start()

    def _boot(self):
        self.on_state("carregando")
        try:
            self.stt.warmup()
        except Exception as e:
            log.exception("Whisper não carregou")
            self.notify(f"Erro ao carregar a transcrição: {e}")
            self.on_state("erro")
            return
        self.set_mic(self.cfg["mic_enabled"])
        threading.Thread(target=self._loop, daemon=True, name="worker").start()

    def shutdown(self):
        self._running = False
        self.speaker.stop()
        self.listener.stop()

    def set_mic(self, on: bool):
        self.cfg["mic_enabled"] = on
        try:
            if on:
                self.listener.start()
            else:
                self.listener.stop()
            self.on_state("ouvindo" if on else "desligado")
        except Exception as e:
            log.exception("Microfone")
            self.notify(f"Não consegui abrir o microfone: {e}")
            self.on_state("erro")

    def _idle_state(self):
        self.on_state("ouvindo" if self.cfg["mic_enabled"] else "desligado")

    # ------------------------------------------------------------ fala
    def speak(self, text: str, voice: str | None = None):
        self.on_state("falando")
        self.listener.paused.set()          # não ouvir a própria voz
        try:
            self.speaker.say(text, voice)
        finally:
            time.sleep(0.25)
            self.listener.flush()
            self.listener.paused.clear()
            self._idle_state()

    def _beep(self, kind="ok"):
        if self.cfg["beeps"]:
            self.listener.paused.set()
            beep(*{"ok": (880, 110), "listen": (660, 90), "fail": (330, 200)}[kind])
            self.listener.paused.clear()

    # ------------------------------------------------------------ escuta
    def _loop(self):
        while self._running:
            seg = self.listener.next_segment(0.5)
            if seg is None or not self.cfg["mic_enabled"]:
                continue
            try:
                self._handle_segment(seg)
            except Exception:
                log.exception("Erro processando fala")
                self._idle_state()

    def _analyze(self, text):
        return wake.analyze(text, self.cfg["sensitivity"], self.cfg["wake_variants"])

    def _handle_segment(self, seg):
        text = self.stt.transcribe(seg)
        r = self._analyze(text)
        log.info("Ouvi: %r -> %s (%.0f)", text, r.action, r.score)
        if r.action == "ignore":
            return
        self.on_state("processando")
        if self.cfg["whisper_model"] != self.cfg["whisper_wake_model"]:
            text2 = self.stt.transcribe(seg, accurate=True)
            r2 = self._analyze(text2)
            log.info("Refinado: %r -> %s (%.0f)", text2, r2.action, r2.score)
            if r2.action == "ignore" and r.action == "ambiguous":
                return self._idle_state()
            if r2.action != "ignore":
                r = r2

        if r.action == "send":
            self.dispatch(r.command)
        elif r.action == "listen_next":
            self._listen_command()
        else:  # ambiguous
            verdict, cmd = self.llm.classify(r.text)
            log.info("Ollama: %s / %r", verdict, cmd)
            if verdict == "sim":
                self.dispatch(cmd or r.command)
            elif verdict == "nao":
                self._idle_state()
            else:
                self._confirm(cmd or r.command)

    def _hear(self, timeout=8.0) -> str:
        self.listener.flush()
        self.on_state("ouvindo")
        seg = self.listener.next_segment(timeout)
        if seg is None:
            return ""
        self.on_state("processando")
        return self.stt.transcribe(seg, accurate=True)

    def _listen_command(self):
        self._beep("listen")
        cmd = self._hear()
        if cmd:
            r = self._analyze(cmd)
            self.dispatch(r.command if r.action == "send" else cmd)
        else:
            self._beep("fail")
            self._idle_state()

    def _confirm(self, cmd: str):
        if not cmd:
            self.speak("Oi? É comigo?")
            if wake.yes_no(self._hear(6)) == "sim":
                return self._listen_command()
            return self._idle_state()
        self.speak(f"É comigo? Quer que eu envie: {cmd}?")
        ans = self._hear(7)
        yn = wake.yes_no(ans)
        log.info("Confirmação: %r -> %s", ans, yn)
        if yn == "sim":
            self.dispatch(cmd)
        elif yn == "nao":
            self.speak("Tá bom, não enviei.")
        else:
            self.speak("Não entendi. Não enviei nada.")

    # ------------------------------------------------------------ envio
    def dispatch(self, cmd: str):
        cmd = cmd.strip()
        if not cmd:
            return self._idle_state()
        log.info("Enviando: %r", cmd)
        self._beep("ok")
        try:
            if self.cfg["send_mode"] == "cli":
                self.on_state("processando")
                threading.Thread(target=self._run_cli, args=(cmd,), daemon=True).start()
            else:
                send_desktop(cmd, self.cfg)
                self.awaiting_until = time.time() + AWAIT_WINDOW
                self.notify(f"Enviado: {cmd}")
        except SendError as e:
            self.speak(str(e))
        finally:
            self._idle_state()

    def _run_cli(self, cmd):
        try:
            out = send_cli(cmd, self.cfg)
            if self.cfg["read_mode"] != "nunca":
                self.speak_response(out)
        except Exception as e:
            log.exception("CLI")
            self.speak(f"Deu erro no Claude: {e}")

    # ------------------------------------------------------------ respostas
    def _should_read(self) -> bool:
        mode = self.cfg["read_mode"]
        return mode == "sempre" or (mode == "voz" and time.time() < self.awaiting_until)

    def on_stop(self, payload: dict):
        if not self._should_read():
            return
        time.sleep(0.4)  # dá tempo do transcript ser gravado
        text = from_stop_payload(payload)
        log.info("Resposta do Claude (%d caracteres)", len(text))
        if self.cfg["read_mode"] == "voz":
            self.awaiting_until = 0
        self.speak_response(text)

    def on_notify(self, payload: dict):
        if not self.cfg["speak_notifications"] or not self._should_read():
            return
        msg = str(payload.get("message", "")).lower()
        if "permission" in msg or "permiss" in msg:
            self.speak("O Claude precisa da sua permissão na tela.")
        elif "waiting for your input" in msg:
            return
        elif msg:
            self.speak("O Claude mandou um aviso na tela.")

    def speak_response(self, text: str):
        clean = clean_for_speech(text)
        if not clean:
            return
        limit = int(self.cfg["max_speech_chars"])
        if len(clean) > limit and self.cfg["summarize_long"]:
            summary = self.llm.summarize(clean)
            if summary:
                return self.speak(clean_for_speech(summary) + " Os detalhes estão na tela.")
        short, cut = truncate(clean, limit)
        self.speak(short + (" O resto está na tela." if cut else ""))
