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
    srv = hook_server.start(lambda p: None, lambda p: None, port=0, panel=escritorio.PANEL)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/escritorio/mesa-ao-vivo.html?ark_gpu=cpu") as r:
            assert r.status == 200 and b"<html" in r.read()[:2000].lower()
        try:
            urllib.request.urlopen(base + "/config.py")
            assert False, "não deve servir outros arquivos"
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()


def test_ponte_api():
    import json
    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import escritorio
    import hook_server
    import proxy

    seen = {}

    class Fake(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.update(path=self.path, method=self.command, key=self.headers.get("X-MBX-APIKEY"),
                        cookie=self.headers.get("Cookie"), body=self.rfile.read(n) if n else b"")
            data = b'{"ok": true}'
            self.send_response(200 if "erro" not in self.path else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = _ok

    fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    old = dict(proxy.TARGETS)
    proxy.TARGETS["binance-demo"] = f"http://127.0.0.1:{fake.server_address[1]}"
    escritorio.PANEL.status = {"version": "t"}
    srv = hook_server.start(lambda p: None, lambda p: None, port=0, panel=escritorio.PANEL)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/api/status") as r:
            st = json.loads(r.read())
            assert st["local"] is True and st["app"] == "ARK Trader" and st["version"] == "t" and st["ws"] is False
        req = urllib.request.Request(base + "/api/binance-demo/api/v3/account?timestamp=1&signature=abc",
                                     headers={"X-MBX-APIKEY": "k123", "Cookie": "x=1"})
        with urllib.request.urlopen(req) as r:
            assert json.loads(r.read()) == {"ok": True}
        assert seen["path"] == "/api/v3/account?timestamp=1&signature=abc" and seen["key"] == "k123"
        assert seen["cookie"] is None  # só repassa os cabeçalhos permitidos
        with urllib.request.urlopen(base + "/api/binance/demo/api/v3/account?x=1") as r:  # apelido da v17
            r.read()
        assert seen["path"] == "/api/v3/account?x=1"
        proxy.TARGETS["binance-testnet"] = proxy.TARGETS["binance-demo"]
        with urllib.request.urlopen(base + "/api/binance/testnet/api/v3/time") as r:
            r.read()
        assert seen["path"] == "/api/v3/time"
        for k in list(proxy.TARGETS):
            if k != "binance-demo":
                proxy.TARGETS[k] = "http://127.0.0.1:9"  # porta fechada
        with urllib.request.urlopen(base + "/api/diag") as r:
            d = json.loads(r.read())
        assert d["binance-demo"]["ok"] is True and d["ollama"]["ok"] is False and "erro" in d["ollama"]
        try:
            urllib.request.urlopen(base + "/api/binance/live/api/v3/time")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 502 and "127.0.0.1:9" in json.loads(e.read())["error"]
        proxy.TARGETS.update(old)
        proxy.TARGETS["binance-demo"] = f"http://127.0.0.1:{fake.server_address[1]}"
        req = urllib.request.Request(base + "/api/binance-demo/api/v3/order", data=b"a=1", method="POST")
        urllib.request.urlopen(req).read()
        assert seen["method"] == "POST" and seen["body"] == b"a=1"
        try:
            urllib.request.urlopen(base + "/api/binance-demo/erro")
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 400  # erro da Binance volta como veio
        for bad in ("/api/outro/x", "/api/binance-demo/../x"):
            try:
                urllib.request.urlopen(base + bad)
                assert False
            except urllib.error.HTTPError as e:
                assert e.code == 404
        # outro site não usa a ponte
        req = urllib.request.Request(base + "/api/status", headers={"Origin": "https://malicioso.com"})
        try:
            urllib.request.urlopen(req)
            assert False
        except urllib.error.HTTPError as e:
            assert e.code == 403
    finally:
        srv.shutdown()
        fake.shutdown()
        proxy.TARGETS.clear()
        proxy.TARGETS.update(old)


def test_escritorio_mais_novo(tmp_path, monkeypatch):
    import escritorio
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(escritorio, "refresh", lambda *a, **k: False)
    emb = escritorio.bundled().read_bytes()
    assert escritorio.page_version(emb) not in ("", "?")
    # cópia baixada antiga: usa a embutida (mais nova)
    escritorio.cache_path().write_bytes(b"<html><script>const PAGE_V='1';</script></html>")
    assert escritorio.page_path() == escritorio.bundled()
    # cópia baixada mais nova: usa a baixada
    escritorio.cache_path().write_bytes(b"<html><script>const PAGE_V='999';</script></html>")
    assert escritorio.page_path() == escritorio.cache_path() and escritorio.last["serving"] == "999"
