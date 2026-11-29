"""Claudinho — assistente de voz local para o Claude Code (ícone na bandeja)."""
import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import time  # noqa: E402

import autostart  # noqa: E402
import claude_hook  # noqa: E402
import hook_server  # noqa: E402
import tts  # noqa: E402
import updater  # noqa: E402
import webbrowser  # noqa: E402
from panel import Panel  # noqa: E402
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
    log.info("Claudinho %s (base %s) em %s", updater.current_version(), updater.base_version(),
             os.path.dirname(os.path.abspath(__file__)))
    icon = pystray.Icon("Claudinho", make_icon(COLORS["carregando"]), "Claudinho")
    ui = {"state": "carregando", "progress": None}

    def refresh_title():
        extra = ui["progress"] or LABELS.get(ui["state"], ui["state"])
        icon.title = f"Claudinho — {extra}"[:127]

    def on_state(state):
        ui["state"] = state
        icon.icon = make_icon(COLORS.get(state, COLORS["erro"]))
        refresh_title()

    def notify(msg):
        log.info("Aviso: %s", msg)
        try:
            icon.notify(msg, "Claudinho")
        except Exception:
            pass

    def on_progress(text):
        was = ui["progress"]
        ui["progress"] = text
        if text and not was:
            what = text.rsplit(" ", 4)[0] if "%" in text else text  # "baixando voz Faber"
            notify(f"{what.capitalize()}… Passe o mouse no ícone para ver a porcentagem.")
        elif was and not text:
            notify("Download concluído.")
        refresh_title()

    a = Assistant(cfg, on_state, notify, on_progress)
    actions = {}
    panel = Panel(a, cfg, ui, actions)

    # ao reiniciar após atualização, a instância antiga pode levar uns segundos para fechar
    for attempt in range(20 if "--restarted" in sys.argv else 1):
        try:
            hook_server.start(a.on_stop, a.on_notify, panel=panel)
            break
        except OSError:
            if attempt < 19 and "--restarted" in sys.argv:
                time.sleep(0.5)
                continue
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

    def set_device(value):
        if cfg["whisper_device"] != value:
            cfg["whisper_device"] = value
            threading.Thread(target=a.reload_stt, daemon=True).start()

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
                a.shutdown()
                updater.restart()
                icon.stop()
        except Exception as e:
            log.warning("Atualização falhou: %s", e)
            if manual:
                notify(f"Não consegui verificar atualizações: {e}")

    actions["check_update"] = lambda: check_update(manual=True)

    def update_loop():
        time.sleep(20)
        while True:
            if cfg["auto_update"]:
                check_update()
            time.sleep(6 * 3600)

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: f"Claudinho — {icon.title.split('— ')[-1]}", None, enabled=False),
        pystray.MenuItem("Abrir painel", lambda i, it: webbrowser.open(panel.url), default=True),
        pystray.MenuItem("Microfone ligado", lambda i, it: a.set_mic(not cfg["mic_enabled"]),
                         checked=lambda item: cfg["mic_enabled"]),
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
        pystray.MenuItem("Pausa que encerra a frase", pystray.Menu(
            pystray.MenuItem("Curta (0,5 s, mais rápido)", set_cfg("silence_ms", 500),
                             checked=is_cfg("silence_ms", 500), radio=True),
            pystray.MenuItem("Normal (0,7 s)", set_cfg("silence_ms", 700),
                             checked=is_cfg("silence_ms", 700), radio=True),
            pystray.MenuItem("Longa (1,1 s, para quem pausa ao falar)", set_cfg("silence_ms", 1100),
                             checked=is_cfg("silence_ms", 1100), radio=True))),
        pystray.MenuItem("Respondo rápido antes de mandar pro Claude",
                         lambda i, it: cfg.__setitem__("ack_tasks", not cfg["ack_tasks"]),
                         checked=lambda item: cfg["ack_tasks"]),
        pystray.MenuItem("Respondo perguntas simples sozinho (modelo local)",
                         lambda i, it: cfg.__setitem__("local_chat", not cfg["local_chat"]),
                         checked=lambda item: cfg["local_chat"]),
        pystray.MenuItem("Processar a voz em", pystray.Menu(
            *[pystray.MenuItem(lbl, (lambda v: (lambda i, it: set_device(v)))(val),
                               checked=is_cfg("whisper_device", val), radio=True)
              for val, lbl in (("auto", "Automático"), ("cuda", "Placa de vídeo (GPU)"), ("cpu", "Processador (CPU + RAM)"))])),
        pystray.MenuItem("Modelo local em", pystray.Menu(
            *[pystray.MenuItem(lbl, set_cfg("llm_device", val), checked=is_cfg("llm_device", val), radio=True)
              for val, lbl in (("auto", "Automático"), ("gpu", "Placa de vídeo (GPU)"), ("cpu", "Processador (CPU + RAM)"))])),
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
        pystray.MenuItem(lambda item: f"Procurar atualização (versão {updater.current_version()})",
                         bg(lambda: check_update(manual=True))),
        pystray.MenuItem("Abrir configurações", lambda i, it: os.startfile(str(cfg.path))),
        pystray.MenuItem("Abrir log", lambda i, it: os.startfile(str(app_dir() / "claudinho.log"))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Sair", quit_),
    )
    icon.menu = menu

    def setup(icon_):
        icon_.visible = True
        a.start()
        threading.Thread(target=update_loop, daemon=True).start()

    icon.run(setup=setup)


if __name__ == "__main__":
    main()
