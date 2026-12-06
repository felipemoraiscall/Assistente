"""Claudinho 2 — botão flutuante que lê em voz alta o texto selecionado (ou copiado)."""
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
import button  # noqa: E402
import hook_server  # noqa: E402
import tts  # noqa: E402
import updater  # noqa: E402
from config import Config, app_dir  # noqa: E402
from textutil import clean_for_speech, from_stop_payload  # noqa: E402

HINT = "Selecione um texto e clique no botão. Ou copie o texto antes."


def make_icon(color: str = "#d97757") -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color)
    d.polygon([(16, 26), (24, 26), (34, 17), (34, 47), (24, 38), (16, 38)], fill="white")  # alto-falante
    d.arc((30, 22, 44, 42), start=-55, end=55, fill="white", width=3)
    d.arc((30, 15, 52, 49), start=-55, end=55, fill="white", width=3)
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
    log.info("Claudinho %s (base %s) — modo botão", updater.current_version(), updater.base_version())
    icon = pystray.Icon("Claudinho", make_icon(), "Claudinho — selecione um texto e clique no botão")

    def notify(msg):
        log.info("Aviso: %s", msg)
        try:
            icon.notify(msg, "Claudinho")
        except Exception:
            pass

    speaker = tts.Speaker(cfg, on_error=notify)
    state = {"busy": False, "cancel": False, "last_claude": ""}
    btn = None

    def set_state(s):
        if btn:
            btn.set_state(s)

    def speak(text):
        set_state("speaking")
        try:
            speaker.say(text)
        finally:
            set_state("idle")

    def stop():
        speaker.stop()
        set_state("idle")

    def read_selection():
        """Clique no botão / Ctrl+Shift+L: lê a seleção; clicando de novo, para."""
        if state["busy"] or speaker.speaking.is_set():
            state["cancel"] = True
            stop()
            return
        state["busy"], state["cancel"] = True, False
        set_state("busy")
        try:
            text, origem = button.grab_text()
            log.info("Lendo %s (%d caracteres)", origem, len(text))
            text = clean_for_speech(text)
            if state["cancel"]:
                return
            speak(text if text else "Não achei texto. " + HINT)
        except Exception as e:
            log.exception("Falha ao ler")
            notify(f"Não consegui ler: {e}")
        finally:
            state["busy"] = False
            set_state("idle")

    def read_last_claude():
        txt = clean_for_speech(state["last_claude"])
        speak(txt or "Ainda não chegou nenhuma resposta do Claude Code neste computador.")

    # o Claude Code desktop (neste PC) avisa quando termina uma resposta; guardamos para ler sob demanda
    def on_stop(payload):
        try:
            state["last_claude"] = from_stop_payload(payload) or state["last_claude"]
        except Exception as e:
            log.warning("Hook: %s", e)

    for attempt in range(20 if "--restarted" in sys.argv else 1):
        try:
            hook_server.start(on_stop, lambda p: None)
            break
        except OSError:
            if attempt < 19 and "--restarted" in sys.argv:
                time.sleep(0.5)
                continue
            log.error("Porta ocupada: o Claudinho já está aberto.")
            return

    # ---------- voz
    def choose_voice(vid):
        def _f(*_):
            cfg["voice"] = vid
            threading.Thread(target=lambda: speak(tts.SAMPLE), daemon=True).start()
        return _f

    def change_rate(delta):
        cfg["speech_rate"] = round(min(1.8, max(0.6, float(cfg["speech_rate"]) + delta)), 2)
        speak(f"Velocidade {cfg['speech_rate']}.")

    def voice_items():
        items = [pystray.MenuItem(label, choose_voice(vid), checked=(lambda v: lambda item: cfg["voice"] == v)(vid),
                                  radio=True) for vid, label in tts.list_voices()]
        items += [pystray.Menu.SEPARATOR,
                  pystray.MenuItem("Mais devagar", lambda *_: threading.Thread(target=change_rate, args=(-0.1,), daemon=True).start()),
                  pystray.MenuItem("Mais rápido", lambda *_: threading.Thread(target=change_rate, args=(0.1,), daemon=True).start())]
        return items

    # ---------- atualização
    def quit_(*_):
        speaker.stop()
        if btn:
            btn.close()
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
                speaker.stop()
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

    def toggle_button(*_):
        cfg["show_button"] = not cfg["show_button"]
        btn.set_visible(cfg["show_button"])

    def bg(f):
        return lambda *_: threading.Thread(target=f, daemon=True).start()

    # ---------- botão flutuante (botão direito abre um menu curto)
    def button_menu(hwnd):
        button.popup_menu(hwnd, [
            ("Parar de falar", stop),
            ("Ler última resposta do Claude Code (deste PC)", read_last_claude),
            None,
            ("Esconder botão (volta pelo ícone perto do relógio)", lambda: toggle_button()),
            ("Sair do Claudinho", quit_),
        ])

    btn = button.FloatingButton(cfg, read_selection, button_menu)

    icon.menu = pystray.Menu(
        pystray.MenuItem("Ler texto selecionado (Ctrl+Shift+L)", bg(read_selection), default=True),
        pystray.MenuItem("Parar de falar", lambda *_: stop()),
        pystray.MenuItem("Ler última resposta do Claude Code (deste PC)", bg(read_last_claude)),
        pystray.MenuItem("Mostrar botão flutuante", toggle_button, checked=lambda item: cfg["show_button"]),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Voz", pystray.Menu(voice_items)),
        pystray.MenuItem("Iniciar com o Windows", lambda *_: autostart.set_enabled(not autostart.is_enabled()),
                         checked=lambda item: autostart.is_enabled()),
        pystray.MenuItem(lambda item: f"Procurar atualização (versão {updater.current_version()})",
                         bg(lambda: check_update(manual=True))),
        pystray.MenuItem("Abrir log", lambda *_: os.startfile(str(app_dir() / "claudinho.log"))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", quit_),
    )

    def setup(icon_):
        icon_.visible = True
        btn.start()
        threading.Thread(target=update_loop, daemon=True).start()
        if "--restarted" in sys.argv:
            notify("Claudinho atualizado: agora é só selecionar um texto e clicar no botão flutuante.")
        # carrega a voz em segundo plano para o primeiro clique ser rápido
        threading.Thread(target=lambda: speaker._load_piper(cfg["voice"].split(":", 1)[-1])
                         if not cfg["voice"].startswith("sapi:") else None, daemon=True).start()

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
