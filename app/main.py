"""Claudinho 3 — sem leitura em voz alta (agora a voz é a ligação do app Claude).

Fica só o ícone perto do relógio, que se atualiza sozinho. É a base para as próximas funções.
"""
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import autostart  # noqa: E402
import hook_server  # noqa: E402
import updater  # noqa: E402
from config import Config, app_dir  # noqa: E402


def make_icon(color: str = "#d97757") -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color)
    d.ellipse((18, 18, 46, 46), outline="white", width=6)  # um "C" simples
    d.rectangle((36, 27, 48, 37), fill=color)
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
    log.info("Claudinho %s (base %s) — sem leitura em voz", updater.current_version(), updater.base_version())
    icon = pystray.Icon("Claudinho", make_icon(), "Claudinho")

    def notify(msg):
        log.info("Aviso: %s", msg)
        try:
            icon.notify(msg, "Claudinho")
        except Exception:
            pass

    # a porta local só garante um Claudinho aberto por vez
    # (e responde aos hooks antigos do Claude Code sem fazer nada)
    for attempt in range(20 if "--restarted" in sys.argv else 1):
        try:
            hook_server.start(lambda p: None, lambda p: None)
            break
        except OSError:
            if attempt < 19 and "--restarted" in sys.argv:
                time.sleep(0.5)
                continue
            log.error("Porta ocupada: o Claudinho já está aberto.")
            return

    def quit_(*_):
        icon.stop()

    def check_update(manual=False):
        try:
            info = updater.check()
            if not info:
                if manual:
                    notify(f"Você já está na versão mais nova ({updater.current_version()}).")
                return
            msg = updater.install(info)
            notify(msg)
            if msg.startswith("Atualizado"):
                updater.restart()
                quit_()
        except Exception as e:
            log.warning("Atualização falhou: %s", e)
            if manual:
                notify(f"Não consegui verificar atualizações: {e}")

    def update_loop():
        time.sleep(20)
        while True:
            if cfg["auto_update"]:
                check_update()
            time.sleep(6 * 3600)

    def bg(f):
        return lambda *_: threading.Thread(target=f, daemon=True).start()

    icon.menu = pystray.Menu(
        pystray.MenuItem(lambda item: f"Claudinho {updater.current_version()}", None, enabled=False),
        pystray.MenuItem("Procurar atualização", bg(lambda: check_update(manual=True)), default=True),
        pystray.MenuItem("Iniciar com o Windows", lambda *_: autostart.set_enabled(not autostart.is_enabled()),
                         checked=lambda item: autostart.is_enabled()),
        pystray.MenuItem("Abrir log", lambda *_: os.startfile(str(app_dir() / "claudinho.log"))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", quit_),
    )

    def setup(icon_):
        icon_.visible = True
        threading.Thread(target=update_loop, daemon=True).start()
        if "--restarted" in sys.argv:
            notify("Claudinho atualizado: a leitura em voz alta foi removida. "
                   "Para falar com o Claude, use a ligação do app.")

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
