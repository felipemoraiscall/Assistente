"""Configuração do Claudinho (salva em %APPDATA%\\Claudinho\\config.json)."""
import json
import os
import threading
from pathlib import Path

APP_NAME = "Claudinho"
HOOK_PORT = 47821


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def models_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / APP_NAME / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULTS = {
    # Escuta
    "mic_enabled": True,
    "mic_device": None,            # None = microfone padrão do Windows
    "sensitivity": "media",        # baixa | media | alta
    "silence_ms": 700,             # silêncio que encerra uma fala (curto 500 / normal 700 / longo 1100)
    "vad_aggressiveness": 3,       # 0..3 (webrtcvad)
    # Palavra de ativação
    "wake_word": "claudinho",
    "wake_variants": ["claudinho", "claudino", "cloudinho", "clodinho", "claudim", "claudiño"],
    # Transcrição (faster-whisper)
    "whisper_wake_model": "base",  # modelo rápido que roda em toda fala
    "whisper_model": "small",      # modelo melhor, só quando ouviu "Claudinho"
    "whisper_device": "auto",      # auto | cuda | cpu
    "language": "pt",
    # Modelo local (Ollama) para tirar dúvidas
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen2.5:3b",
    "use_ollama": True,
    "llm_device": "auto",          # auto | gpu | cpu (cpu = só processador e memória RAM)
    "ollama_keep_alive": "60m",    # mantém o modelo carregado (resposta mais rápida)
    "ack_tasks": True,             # responde na hora "Beleza, mandei pro Claude..."
    "local_chat": True,            # perguntas simples o modelo local responde sozinho
    # Envio
    "send_mode": "desktop",        # desktop | cli
    "desktop_process": "claude.exe",
    "desktop_auto_enter": True,
    "desktop_return_focus": False,
    "cli_workdir": str(Path.home()),
    "cli_extra_args": ["--continue"],
    # Voz
    "voice": "edge:pt-BR-FranciscaNeural",  # natural (online); sem internet cai na Faber local
    "speech_rate": 1.0,
    "read_mode": "voz",            # voz (só respostas de comandos por voz) | sempre | nunca
    "max_speech_chars": 700,
    "summarize_long": True,
    "speak_notifications": True,
    "beeps": True,
    "auto_update": True,
    # Botão flutuante (2.0)
    "show_button": True,
    "button_pos": None,            # [x, y] na tela; None = canto direito
    # ARK Trader
    "gpu": "auto",                 # auto (a dedicada, se houver) | nome da placa | cpu
}


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or (app_dir() / "config.json")
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if "_v" not in saved:  # 1.0 gravava tudo; mantém só o que a pessoa escolhe na bandeja
                    keep = ("voice", "sensitivity", "read_mode", "send_mode", "mic_enabled", "speech_rate")
                    saved = {k: v for k, v in saved.items() if k in keep}
                self.data.update(saved)
            except Exception:
                pass
        self.save()

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        with self._lock:
            self.data[k] = v
        self.save()

    def save(self):
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            # grava só o que difere do padrão: novos padrões chegam com as atualizações
            diff = {k: v for k, v in self.data.items() if DEFAULTS.get(k, object()) != v}
            diff["_v"] = 2
            tmp.write_text(json.dumps(diff, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
