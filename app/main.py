"""Claudinho — assistente de voz local para o Claude Code (ícone na bandeja)."""
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import autostart  # noqa: E402
import claude_hook  # noqa: E402
import hook_server  # noqa: E402
import tts  # noqa: E402
from assistant import Assistant  # noqa: E402
from config import Config, app_dir  # noqa: E402

COLORS = {"ouvindo": "#2ea043", "desligado": "#8b949e", "processando": "#d29922",
          "falando": "#388bfd", "carregando": "#a371f7", "erro": "#f85149"}
LABELS = {"ouvindo": "ouvindo (diga “Claudinho”)", "desligado": "microfone desligado",
          "processando": "pensando…", "falando": "falando…", "carregando": "carregando modelos…",
          "erro": "erro (veja o log)"}


def make_icon(color: str) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color)
    # microfone estilizado
    d.rounded_rectangle((24, 12, 40, 38), radius=8, fill="white")
    d.arc((16, 22, 48, 46), start=0, end=180, fill="white", width=4)
    d.line((32, 46, 32, 53), fill="white", width=4)
    d.line((24, 53, 40, 53), fill="white", width=4)
    return img


def setup_logging():
    h = RotatingFileHandler(app_dir() / "claudinho.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handlers = [h]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main():
    setup_logging()
    log = logging.getLogger("claudinho")
    cfg = Config()
    icon = pystray.Icon("Claudinho", make_icon(COLORS["carregando"]), "Claudinho")

    def on_state(state):
        icon.icon = make_icon(COLORS.get(state, COLORS["erro"]))
        icon.title = f"Claudinho — {LABELS.get(state, state)}"

    def notify(msg):
        try:
            icon.notify(msg, "Claudinho")
        except Exception:
            pass

    a = Assistant(cfg, on_state, notify)

    try:
        hook_server.start(a.on_stop, a.on_notify)
    except OSError:
        log.error("Porta ocupada: o Claudinho já está aberto.")
        return

    # instala os hooks do Claude Code na primeira execução
    if not claude_hook.is_installed():
        try:
            log.info(claude_hook.install())
        except Exception as e:
            log.warning("Não instalei os hooks: %s", e)

    bg = lambda f: (lambda *_: threading.Thread(target=f, daemon=True).start())  # noqa: E731

    # ---------- menu
    def set_cfg(key, value):
        def _f(icon_, item):
            cfg[key] = value
        return _f

    def is_cfg(key, value):
        return lambda item: cfg[key] == value

    def choose_voice(vid):
        def _f(icon_, item):
            cfg["voice"] = vid
            bg(lambda: a.speak(tts.SAMPLE, vid))()
        return _f

    def voice_items():
        items = [pystray.MenuItem(label, choose_voice(vid), checked=is_cfg("voice", vid), radio=True)
                 for vid, label in tts.list_voices()]
        items += [pystray.Menu.SEPARATOR,
                  pystray.MenuItem("Ouvir amostra da voz atual", bg(lambda: a.speak(tts.SAMPLE))),
                  pystray.MenuItem("Ouvir todas as vozes", bg(preview_all)),
                  pystray.MenuItem("Mais devagar", bg(lambda: change_rate(-0.1))),
                  pystray.MenuItem("Mais rápido", bg(lambda: change_rate(+0.1)))]
        return items

    def preview_all():
        for vid, label in tts.list_voices():
            a.speak(f"{label.split('·')[-1].split('(')[0].strip()}. {tts.SAMPLE}", vid)

    def change_rate(delta):
        cfg["speech_rate"] = round(min(1.8, max(0.6, float(cfg["speech_rate"]) + delta)), 2)
        a.speak(f"Velocidade {cfg['speech_rate']}.")

    def toggle_autostart(icon_, item):
        autostart.set_enabled(not autostart.is_enabled())

    def install_hooks(icon_, item):
        try:
            notify(claude_hook.install())
        except Exception as e:
            notify(f"Erro: {e}")

    def quit_(icon_, item):
        a.shutdown()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: f"Claudinho — {icon.title.split('— ')[-1]}", None, enabled=False),
        pystray.MenuItem("Microfone ligado", lambda i, it: a.set_mic(not cfg["mic_enabled"]),
                         checked=lambda item: cfg["mic_enabled"], default=True),
        pystray.MenuItem("Parar de falar", lambda i, it: a.speaker.stop()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Voz", pystray.Menu(voice_items)),
        pystray.MenuItem("Sensibilidade ao “Claudinho”", pystray.Menu(
            pystray.MenuItem("Baixa (menos falsos alarmes)", set_cfg("sensitivity", "baixa"),
                             checked=is_cfg("sensitivity", "baixa"), radio=True),
            pystray.MenuItem("Média", set_cfg("sensitivity", "media"),
                             checked=is_cfg("sensitivity", "media"), radio=True),
            pystray.MenuItem("Alta (entende mesmo com ruído)", set_cfg("sensitivity", "alta"),
                             checked=is_cfg("sensitivity", "alta"), radio=True))),
        pystray.MenuItem("Ler respostas", pystray.Menu(
            pystray.MenuItem("Só de comandos por voz", set_cfg("read_mode", "voz"),
                             checked=is_cfg("read_mode", "voz"), radio=True),
            pystray.MenuItem("Sempre", set_cfg("read_mode", "sempre"),
                             checked=is_cfg("read_mode", "sempre"), radio=True),
            pystray.MenuItem("Nunca", set_cfg("read_mode", "nunca"),
                             checked=is_cfg("read_mode", "nunca"), radio=True))),
        pystray.MenuItem("Enviar para", pystray.Menu(
            pystray.MenuItem("Claude Code desktop (janela)", set_cfg("send_mode", "desktop"),
                             checked=is_cfg("send_mode", "desktop"), radio=True),
            pystray.MenuItem("Claude Code CLI (segundo plano)", set_cfg("send_mode", "cli"),
                             checked=is_cfg("send_mode", "cli"), radio=True))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Iniciar com o Windows", toggle_autostart, checked=lambda item: autostart.is_enabled()),
        pystray.MenuItem("Reinstalar hooks do Claude Code", install_hooks),
        pystray.MenuItem("Abrir configurações", lambda i, it: os.startfile(str(cfg.path))),
        pystray.MenuItem("Abrir log", lambda i, it: os.startfile(str(app_dir() / "claudinho.log"))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", quit_),
    )
    icon.menu = menu

    def setup(icon_):
        icon_.visible = True
        a.start()

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
