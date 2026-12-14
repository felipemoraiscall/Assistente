import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import claude_hook  # noqa: E402
from config import Config  # noqa: E402
from textutil import chunk_text, clean_for_speech, from_stop_payload, last_assistant_text, truncate  # noqa: E402


def test_transcript(tmp_path):
    lines = [
        {"type": "user", "message": {"role": "user", "content": "oi"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "velho"}]}},
        {"type": "user", "message": {"role": "user", "content": "roda os testes"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Vou rodar."},
                                                      {"type": "tool_use", "name": "Bash"}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Todos passaram."}]}},
    ]
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in lines))
    assert last_assistant_text(str(p)) == "Todos passaram."
    assert from_stop_payload({"transcript_path": str(p)}) == "Todos passaram."
    assert from_stop_payload({"last_assistant_message": "Direto."}) == "Direto."


def test_limpeza():
    md = "## Pronto\n- Corrigi o **bug** em `app.py`\n```py\nprint(1)\n```\nVeja [docs](https://x.com)."
    s = clean_for_speech(md)
    assert "print" not in s and "**" not in s and "https" not in s
    assert "Corrigi o bug em app.py" in s and "docs" in s
    t, cut = truncate("Frase um. Frase dois. Frase três.", 22)
    assert cut and t == "Frase um. Frase dois."


def test_hooks(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo x"}]}]}}))
    claude_hook.install(p)
    claude_hook.install(p)  # idempotente
    d = json.loads(p.read_text())
    assert d["model"] == "opus"
    assert len(d["hooks"]["Stop"]) == 2 and len(d["hooks"]["Notification"]) == 1
    assert claude_hook.is_installed(p)
    claude_hook.uninstall(p)
    d = json.loads(p.read_text())
    assert d["hooks"]["Stop"] == [{"hooks": [{"type": "command", "command": "echo x"}]}]
    assert "Notification" not in d["hooks"]


def test_config_botao(tmp_path):
    p = tmp_path / "config.json"
    c = Config(p)
    assert c["show_button"] is True and c["button_pos"] is None
    c["button_pos"] = [10, 20]
    assert Config(p)["button_pos"] == [10, 20]


def test_codigo_sem_modulos_antigos():
    app = Path(__file__).resolve().parents[1] / "app"
    src = (app / "main.py").read_text(encoding="utf-8")
    assert not (app / "tts.py").exists() and not (app / "button.py").exists()  # 3.0: sem leitura em voz
    for old in ("assistant", "faster_whisper", "webrtcvad", "sounddevice", "llm", "panel", "win32gui", "tts", "button"):
        assert f"import {old}" not in src


def test_trechos_da_voz():
    txt = "Primeira frase curta. " + "Outra frase um pouco maior que a anterior. " * 20
    parts = chunk_text(txt)
    assert parts[0].startswith("Primeira") and len(parts[0]) <= 160
    assert all(len(p) <= 400 for p in parts)
    assert " ".join(parts).split() == txt.split()
    assert all(len(p) <= 400 for p in chunk_text("palavra " * 300))


def test_escritorio_embutido():
    import escritorio
    p = escritorio.bundled()
    assert p.exists() and b"<html" in p.read_bytes()[:2000].lower()
    assert escritorio.RAW_URL.endswith("/main/app/escritorio/mesa-ao-vivo.html")


def test_placa_de_video():
    import escritorio
    import gpu
    ads = [{"name": "Intel(R) UHD Graphics 630", "vendor": "Intel", "kind": "integrada", "vram_mb": 128, "luid": "0,1001"},
           {"name": "NVIDIA GeForce GTX 1050", "vendor": "NVIDIA", "kind": "dedicada", "vram_mb": 4038, "luid": "0,2002"}]
    assert gpu.classify(0x10DE, 4000) == "dedicada" and gpu.classify(0x8086, 128) == "integrada"
    assert gpu.find("auto", ads)["name"].startswith("NVIDIA")
    assert gpu.find("Intel(R) UHD Graphics 630", ads)["luid"] == "0,1001"
    assert gpu.find("cpu", ads) is None and gpu.find("auto", []) is None
    f = gpu.browser_flags("auto", ads)
    assert "--use-adapter-luid=0,2002" in f and "--use-webgpu-power-preference=force-high-performance" in f
    assert "--use-webgpu-power-preference=force-low-power" in gpu.browser_flags("Intel(R) UHD Graphics 630", ads)
    assert gpu.browser_flags("cpu", ads) == ["--disable-gpu"]
    cmd = escritorio.app_command("msedge.exe", "file:///x.html", "auto", ads)
    assert cmd[1] == "--app=file:///x.html" and any(c.startswith("--user-data-dir=") for c in cmd)
    url = escritorio.page_url("cpu", ads)
    assert url.startswith("http://127.0.0.1:") and "ark_gpu=cpu" in url


def test_servidor_entrega_escritorio():
    import urllib.request
    import escritorio
    import hook_server
    escritorio.PANEL.path = escritorio.bundled()
    srv = hook_server.start(lambda p: None, lambda p: None, port=47899, panel=escritorio.PANEL)
    try:
        with urllib.request.urlopen("http://127.0.0.1:47899/escritorio/mesa-ao-vivo.html?ark_gpu=cpu") as r:
            assert r.status == 200 and b"<html" in r.read()[:2000].lower()
        try:
            urllib.request.urlopen("http://127.0.0.1:47899/config.py")
            assert False, "não deve servir outros arquivos"
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()
