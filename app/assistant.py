"""Cérebro do Claudinho: ouve, decide, responde/envia e lê as respostas."""
import collections
import logging
import random
import threading
import time

import wake
from audio import Listener, beep
from llm import LocalLLM
from sender import SendError, send_cli, send_desktop
from stt import Transcriber
from textutil import clean_for_speech, from_stop_payload, truncate
from tts import PIPER_VOICES, Speaker, download_piper, voice_path

log = logging.getLogger(__name__)
AWAIT_WINDOW = 30 * 60  # lê respostas até 30 min depois de um comando de voz
ACKS = ["Beleza, mandei pro Claude.", "Pode deixar, já mandei.", "Feito, mandei pro Claude.", "Certo, enviei."]


class Assistant:
    def __init__(self, cfg, on_state=lambda s: None, notify=lambda msg: None, on_progress=lambda t: None):
        self.cfg = cfg
        self.on_state = on_state
        self.notify = notify
        self.on_progress = on_progress
        self.listener = Listener(cfg)
        self.stt = Transcriber(cfg, progress=on_progress)
        self.llm = LocalLLM(cfg)
        self.speaker = Speaker(cfg, progress=on_progress, on_error=notify)
        self.awaiting_until = 0.0
        self.early_wake = 0.0      # quando o "Claudinho" foi ouvido no meio da fala
        self._busy = threading.Event()
        self._running = False
        self.events = collections.deque(maxlen=80)   # histórico para o painel
        self.state = "carregando"
        _on_state = on_state

        def tracked(state):
            self.state = state
            _on_state(state)
        self.on_state = tracked

    def event(self, kind: str, text: str):
        """kind: ouvi | respondi | enviei | claude | aviso"""
        self.events.append({"t": time.time(), "kind": kind, "text": text})

    # ------------------------------------------------------------ ciclo
    def start(self):
        self._running = True
        threading.Thread(target=self._boot, daemon=True, name="boot").start()

    def _boot(self):
        self.on_state("carregando")
        threading.Thread(target=self._prefetch_voice, daemon=True).start()
        try:
            self.stt.warmup()
        except Exception as e:
            log.exception("Whisper não carregou")
            self.notify(f"Erro ao carregar a transcrição: {e}")
            self.on_state("erro")
            return
        if self.stt.device == "cpu":
            log.warning("Transcrição na CPU: %s", self.stt.gpu_reason)
            self.notify(f"Rodando na CPU (mais lento). Motivo: {self.stt.gpu_reason or 'desconhecido'}")
        if not self.llm.available():
            log.info("Modelo local indisponível: %s", self.llm.status)
            self.notify(f"Modelo local: {self.llm.status}. Sem ele eu pergunto mais vezes se é comigo.")
        else:
            threading.Thread(target=self.llm.warm, daemon=True).start()
        self.set_mic(self.cfg["mic_enabled"])
        threading.Thread(target=self._loop, daemon=True, name="worker").start()
        threading.Thread(target=self._partial_loop, daemon=True, name="partials").start()
        if self.cfg["read_mode"] != "nunca":
            self.speak("Claudinho pronto.")

    def reload_stt(self):
        prev = self.state
        self.on_state("carregando")
        try:
            self.stt.reload()
            where = "na placa de vídeo" if self.stt.device == "cuda" else "no processador"
            msg = f"Transcrição agora {where}."
            if self.cfg["whisper_device"] == "cuda" and self.stt.device != "cuda":
                msg = f"Não deu para usar a placa de vídeo: {self.stt.gpu_reason}"
            self.notify(msg)
            self.event("aviso", msg)
        except Exception as e:
            log.exception("Recarregar transcrição")
            self.notify(f"Erro ao trocar: {e}")
        self.on_state(prev if prev not in ("carregando",) else "ouvindo")
        self._idle_state()

    def _prefetch_voice(self):
        vid = self.cfg["voice"].split(":", 1)[-1]
        if self.cfg["voice"].startswith("piper:") and vid in PIPER_VOICES and not voice_path(vid):
            try:
                download_piper(vid, self.on_progress)
            except Exception as e:
                log.warning("Não baixei a voz %s: %s", vid, e)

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
    def _mute(self):
        self.on_state("falando")
        self.listener.paused.set()          # não ouvir a própria voz

    def _unmute(self):
        time.sleep(0.25)
        self.listener.flush()
        self.listener.paused.clear()
        self._idle_state()

    def speak(self, text: str, voice: str | None = None):
        self._mute()
        try:
            self.speaker.say(text, voice)
        finally:
            self._unmute()

    def speak_stream(self, chunks) -> str:
        self._mute()
        try:
            return self.speaker.say_stream(chunks)
        finally:
            self._unmute()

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
            self._busy.set()
            try:
                self._handle_segment(seg)
            except Exception:
                log.exception("Erro processando fala")
                self._idle_state()
            finally:
                self._busy.clear()

    def _partial_loop(self):
        """Transcreve enquanto você fala: se ouvir "Claudinho", já prepara o modelo local."""
        while self._running:
            try:
                audio = self.listener.partials.get(timeout=0.5)
            except Exception:
                continue
            if self._busy.is_set() or self.listener.paused.is_set() or not self.stt.lock.acquire(timeout=0.05):
                continue
            try:
                text = self.stt._transcribe(audio, accurate=False)
            except Exception:
                continue
            finally:
                self.stt.lock.release()
            r = self._analyze(text)
            if r.action != "ignore" and time.time() - self.early_wake > 10:
                log.info("Ouvi o nome enquanto você falava: %r", text)
                self.early_wake = time.time()
                self.on_state("processando")
                threading.Thread(target=self.llm.warm, daemon=True).start()

    def _analyze(self, text):
        return wake.analyze(text, self.cfg["sensitivity"], self.cfg["wake_variants"])

    def _handle_segment(self, seg):
        early = time.time() - self.early_wake < 20
        self.early_wake = 0.0
        two_models = self.cfg["whisper_model"] != self.cfg["whisper_wake_model"]
        if early and two_models:
            # já sabemos que tem "Claudinho": pula a passada rápida
            text = self.stt.transcribe(seg, accurate=True)
            r = self._analyze(text)
            log.info("Ouvi (direto): %r -> %s (%.0f)", text, r.action, r.score)
            if r.action == "ignore":
                return self._idle_state()
        else:
            text = self.stt.transcribe(seg)
            r = self._analyze(text)
            log.info("Ouvi: %r -> %s (%.0f)", text, r.action, r.score)
            if r.action == "ignore":
                return self._idle_state() if early else None
            self.on_state("processando")
            if two_models:
                text2 = self.stt.transcribe(seg, accurate=True)
                r2 = self._analyze(text2)
                log.info("Refinado: %r -> %s (%.0f)", text2, r2.action, r2.score)
                if r2.action == "ignore" and r.action == "ambiguous":
                    return self._idle_state()
                if r2.action != "ignore":
                    r = r2

        self.event("ouvi", r.text)
        if r.action == "send":
            self.act(r.command, r.text)
        elif r.action == "listen_next":
            self._listen_command()
        else:  # ambiguous
            route = self.llm.route(r.text)
            log.info("Modelo local: %s", route)
            if route["dirigido"] == "nao":
                return self._idle_state()
            cmd = route["comando"] or r.command
            if route["dirigido"] == "incerto":
                return self._confirm(cmd)
            self._do_route(route, cmd)

    # ------------------------------------------------------------ decidir: Claude ou conversa local
    def act(self, cmd: str, raw: str = ""):
        cmd = cmd.strip()
        if not cmd:
            return self._idle_state()
        guess = wake.looks_like_task(cmd)
        if guess is True or not self.cfg["local_chat"] or not self.llm.available():
            return self.dispatch(cmd)
        if guess is False:
            return self.converse(cmd)
        route = self.llm.route(raw or cmd)
        log.info("Modelo local: %s", route)
        self._do_route(route, cmd)

    def _do_route(self, route, cmd):
        if route["tipo"] == "conversa" and self.cfg["local_chat"]:
            self.converse(cmd)
        else:
            self.dispatch(cmd, ack=route.get("resposta") or None)

    def converse(self, text: str):
        log.info("Conversa local: %r", text)
        self.on_state("processando")
        try:
            said = self.speak_stream(self.llm.chat_stream(text))
            log.info("Respondi: %r", said)
            self.event("respondi", said)
        except Exception as e:
            log.warning("Conversa local falhou (%s); mandando pro Claude", e)
            self.dispatch(text)

    def _hear(self, timeout=10.0, beep_first=True) -> str:
        """Espera uma resposta (ex.: depois de perguntar "É comigo?")."""
        self.listener.flush()
        if beep_first:
            self._beep("listen")          # sinal de "pode falar"
            self.listener.flush()
        self.on_state("ouvindo")
        self.listener.lenient.set()       # "sim"/"não" são curtos: detecção mais sensível
        try:
            seg = self.listener.next_segment(timeout)
        finally:
            self.listener.lenient.clear()
        if seg is None:
            log.info("Não ouvi resposta em %.0f s", timeout)
            return ""
        self.on_state("processando")
        text = self.stt.transcribe(seg, accurate=True)
        log.info("Resposta ouvida: %r", text)
        return text

    def _listen_command(self):
        cmd = self._hear()
        if cmd:
            r = self._analyze(cmd)
            self.act(r.command if r.action == "send" else cmd, cmd)
        else:
            self._beep("fail")
            self._idle_state()

    def _confirm(self, cmd: str):
        if not cmd:
            self.speak("Oi? É comigo?")
            if wake.yes_no(self._hear()) == "sim":
                return self._listen_command()
            return self._idle_state()
        self.event("aviso", f"Fiquei na dúvida e perguntei: {cmd}?")
        self.speak(f"É comigo? Você disse: {cmd}?")
        ans = self._hear()
        yn = wake.yes_no(ans)
        log.info("Confirmação: %r -> %s", ans, yn)
        if yn == "sim":
            self.act(cmd)
        elif yn == "nao":
            self.speak("Tá bom.")
        elif ans:
            self.speak("Não entendi. Deixei pra lá.")
        else:
            self.speak("Não ouvi resposta. Deixei pra lá.")

    # ------------------------------------------------------------ envio
    def dispatch(self, cmd: str, ack: str | None = None):
        cmd = cmd.strip()
        if not cmd:
            return self._idle_state()
        log.info("Enviando: %r", cmd)
        self.event("enviei", cmd)
        try:
            if self.cfg["send_mode"] == "cli":
                self.on_state("processando")
                threading.Thread(target=self._run_cli, args=(cmd,), daemon=True).start()
            else:
                send_desktop(cmd, self.cfg)
                self.awaiting_until = time.time() + AWAIT_WINDOW
            if self.cfg["ack_tasks"]:
                self.speak(ack or random.choice(ACKS))
            else:
                self._beep("ok")
        except SendError as e:
            self.event("aviso", str(e))
            self.speak(str(e))
        finally:
            self._idle_state()

    def _run_cli(self, cmd):
        try:
            out = send_cli(cmd, self.cfg)
            self.event("claude", out[:600])
            if self.cfg["read_mode"] != "nunca":
                self.speak_response(out)
        except Exception as e:
            log.exception("CLI")
            self.speak(f"Deu erro no Claude: {e}")

    # ------------------------------------------------------------ respostas do Claude
    def _should_read(self) -> bool:
        mode = self.cfg["read_mode"]
        return mode == "sempre" or (mode == "voz" and time.time() < self.awaiting_until)

    def on_stop(self, payload: dict):
        if not self._should_read():
            return
        time.sleep(0.4)  # dá tempo do transcript ser gravado
        text = from_stop_payload(payload)
        log.info("Resposta do Claude (%d caracteres)", len(text))
        if text:
            self.event("claude", text[:600])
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
