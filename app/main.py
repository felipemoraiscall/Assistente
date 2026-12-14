"""ARK Trader — ícone perto do relógio que abre o escritório (mesa de operações).

Se atualiza sozinho. (Antes se chamava Claudinho; pastas e o .exe mantêm o nome antigo
para a atualização automática continuar funcionando.)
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
import escritorio  # noqa: E402
import gpu  # noqa: E402
import hook_server  # noqa: E402
import updater  # noqa: E402
from config import Config, app_dir  # noqa: E402


APP = "ARK Trader"


def make_icon(size: int = 64) -> Image.Image:
    """Quadrado escuro com velas e uma seta verde subindo."""
    s = size / 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((1 * s, 1 * s, 63 * s, 63 * s), radius=12 * s, fill="#12161f", outline="#f0b90b", width=max(1, round(3 * s)))
    for x, top, bot, col in ((14, 30, 48, "#f6465d"), (25, 26, 44, "#0ecb81"), (36, 20, 38, "#0ecb81")):
        d.line((x * s, (top - 4) * s, x * s, (bot + 4) * s), fill=col, width=max(1, round(2 * s)))
        d.rectangle(((x - 4) * s, top * s, (x + 4) * s, bot * s), fill=col)
    d.line((12 * s, 52 * s, 30 * s, 40 * s, 40 * s, 44 * s, 54 * s, 16 * s), fill="#f0b90b", width=max(1, round(4 * s)), joint="curve")
    d.polygon(((54 * s, 10 * s), (57 * s, 22 * s), (47 * s, 18 * s)), fill="#f0b90b")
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
    log.info("ARK Trader %s (base %s)", updater.current_version(), updater.base_version())
    icon = pystray.Icon("Claudinho", make_icon(), f"{APP} {updater.current_version()} — clique para abrir o escritório")

    def notify(msg):
        log.info("Aviso: %s", msg)
        try:
            icon.notify(msg, APP)
        except Exception:
            pass

    # a porta local entrega a página do escritório e garante um ARK Trader aberto por vez
    # (e responde aos hooks antigos do Claude Code sem fazer nada)
    for attempt in range(20 if "--restarted" in sys.argv else 1):
        try:
            hook_server.start(lambda p: None, lambda p: None, panel=escritorio.PANEL)
            break
        except OSError:
            if attempt < 19 and "--restarted" in sys.argv:
                time.sleep(0.5)
                continue
            log.error("Porta ocupada: o ARK Trader já está aberto.")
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

    adapters = gpu.list_adapters()
    escritorio.PANEL.status = {"version": updater.current_version()}

    last_check = {"t": 0.0}

    def open_office():
        # ao abrir o escritório, confere atualização (no máx. a cada 10 min); se houver, o app reinicia
        if cfg["auto_update"] and time.time() - last_check["t"] > 600:
            last_check["t"] = time.time()
            check_update()
        try:
            escritorio.PANEL.status.update(gpu=gpu.label(cfg["gpu"], adapters))
            escritorio.open_office(cfg["gpu"], adapters)
        except Exception as e:
            log.exception("Falha ao abrir o escritório")
            notify(f"Não consegui abrir o escritório: {e}")

    def choose_gpu(value):
        def _f(*_):
            cfg["gpu"] = value
            notify(f"Placa de vídeo: {gpu.label(value, adapters)}. Vale ao abrir o escritório de novo "
                   "(feche a janela dele antes).")
        return _f

    def gpu_items():
        auto = gpu.label("auto", adapters)
        opts = [("auto", f"Automático ({auto})")]
        opts += [(a["name"], f"{a['name']} ({a['kind']}, {a['vram_mb']} MB)" if a["vram_mb"] else f"{a['name']} ({a['kind']})")
                 for a in adapters]
        opts += [("cpu", "Processador (CPU, sem placa de vídeo)")]
        return [pystray.MenuItem(text, choose_gpu(v), checked=(lambda v: lambda item: cfg["gpu"] == v)(v), radio=True)
                for v, text in opts]

    icon.menu = pystray.Menu(
        pystray.MenuItem("Abrir escritório", bg(open_office), default=True),  # clique no ícone
        pystray.MenuItem("Placa de vídeo", pystray.Menu(gpu_items)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda item: f"{APP} {updater.current_version()}"
                         + (f" · escritório v{escritorio.last['serving']}" if escritorio.last.get("serving") else ""),
                         None, enabled=False),
        pystray.MenuItem("Procurar atualização", bg(lambda: check_update(manual=True))),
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
            notify(f"{APP} atualizado (versão {updater.current_version()}). Clique no ícone perto do relógio para abrir o escritório.")

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
