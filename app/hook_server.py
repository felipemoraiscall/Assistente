"""Servidor local que recebe os hooks do Claude Code (Stop / Notification)."""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from config import HOOK_PORT

log = logging.getLogger(__name__)


def start(on_stop, on_notify, port: int = HOOK_PORT) -> ThreadingHTTPServer:
    """Sobe o servidor. Lança OSError se a porta já estiver em uso (outra instância aberta)."""

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"claudinho ok")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            self.send_response(200)
            self.end_headers()
            try:
                payload = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                payload = {}
            fn = {"/stop": on_stop, "/notify": on_notify}.get(self.path.split("?")[0])
            if fn:
                threading.Thread(target=fn, args=(payload,), daemon=True).start()

    class Srv(ThreadingHTTPServer):
        allow_reuse_address = False  # no Windows, reuse permitiria 2 instâncias na mesma porta
        daemon_threads = True

    srv = Srv(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True, name="hooks").start()
    log.info("Servidor de hooks em 127.0.0.1:%s", port)
    return srv
