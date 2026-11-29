"""Painel no navegador: http://127.0.0.1:47821/?t=<token>"""
import json
import os
import secrets
import threading
from pathlib import Path

import claude_hook
import tts
import updater
from config import HOOK_PORT, app_dir

EDITABLE = {"sensitivity", "silence_ms", "ack_tasks", "local_chat", "read_mode", "send_mode", "voice",
            "speech_rate", "beeps", "summarize_long", "speak_notifications", "auto_update", "ollama_model",
            "whisper_device", "llm_device"}


class Panel:
    def __init__(self, assistant, cfg, ui, actions):
        """ui: dict com 'progress'; actions: dict nome -> função (mic, quit, update...)."""
        self.a = assistant
        self.cfg = cfg
        self.ui = ui
        self.actions = actions
        tok = app_dir() / "panel_token"   # fixo: o link do painel pode ir para os favoritos
        if not tok.exists():
            tok.write_text(secrets.token_urlsafe(16), encoding="utf-8")
        self.token = tok.read_text(encoding="utf-8").strip()
        body = (Path(__file__).resolve().parent / "panel.html").read_bytes()
        self.html = (b'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
                     b'<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
                     b'<style>body{margin:0}[hidden]{display:none!important}</style></head><body>'
                     + body + b"</body></html>")

    @property
    def url(self):
        return f"http://127.0.0.1:{HOOK_PORT}/?t={self.token}"

    # ------------------------------------------------------------------
    def handle(self, method, raw_path, body, headers):
        path = raw_path.split("?")[0]
        if method == "GET" and path == "/":
            return 200, "text/html; charset=utf-8", self.html
        if not path.startswith("/api/"):
            return None
        if headers.get("X-Claudinho-Token") != self.token:
            return 403, "application/json", b'{"erro":"token"}'
        if method == "GET" and path == "/api/state":
            return self._json(self.state())
        if method == "POST" and path == "/api/config":
            key, value = body.get("key"), body.get("value")
            if key not in EDITABLE:
                return 400, "application/json", b'{"erro":"chave"}'
            changed = self.cfg[key] != value
            self.cfg[key] = value
            if key == "whisper_device" and changed:
                threading.Thread(target=self.a.reload_stt, daemon=True).start()
            if key == "llm_device" and changed:
                threading.Thread(target=self.a.llm.warm, daemon=True).start()
            return self._json({"ok": True})
        if method == "POST" and path == "/api/action":
            return self._json(self.action(body.get("action"), body))
        return 404, "application/json", b'{"erro":"rota"}'

    @staticmethod
    def _json(obj):
        return 200, "application/json", json.dumps(obj, ensure_ascii=False).encode("utf-8")

    def state(self):
        a = self.a
        llm_ok = a.llm.available()
        return {
            "state": a.state,
            "progress": self.ui.get("progress"),
            "version": updater.current_version(),
            "device": a.stt.device,
            "gpu_reason": a.stt.gpu_reason,
            "llm": {"ok": llm_ok, "model": self.cfg["ollama_model"], "status": a.llm.status},
            "hooks": claude_hook.is_installed(),
            "config": {k: self.cfg[k] for k in sorted(EDITABLE | {"mic_enabled"})},
            "voices": [{"id": vid, "label": label} for vid, label in tts.list_voices()],
            "events": list(a.events)[-40:][::-1],
        }

    def action(self, name, body):
        a = self.a
        bg = lambda f, *args: threading.Thread(target=f, args=args, daemon=True).start()  # noqa: E731
        if name == "mic":
            a.set_mic(not self.cfg["mic_enabled"])
        elif name == "stop_speaking":
            a.speaker.stop()
        elif name == "preview_voice":
            bg(a.speak, tts.SAMPLE, body.get("voice") or self.cfg["voice"])
        elif name == "say":
            bg(a.speak, str(body.get("text", ""))[:500])
        elif name == "command":
            text = str(body.get("text", "")).strip()[:1000]
            if text:
                a.event("ouvi", f"(digitado) {text}")
                bg(a.act, text, text)
        elif name == "install_hooks":
            return {"ok": True, "msg": claude_hook.install()}
        elif name == "open_log":
            os.startfile(str(app_dir() / "claudinho.log"))
        elif name in self.actions:
            bg(self.actions[name])
        else:
            return {"ok": False, "msg": "ação desconhecida"}
        return {"ok": True}
