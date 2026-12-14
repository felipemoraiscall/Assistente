"""Servidor local (127.0.0.1): recebe os hooks do Claude Code e serve o painel."""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from config import HOOK_PORT

log = logging.getLogger(__name__)
OWN_HOSTS = {f"127.0.0.1:{HOOK_PORT}", f"localhost:{HOOK_PORT}"}


def start(on_stop, on_notify, port: int = HOOK_PORT, panel=None) -> ThreadingHTTPServer:
    """Sobe o servidor. Lança OSError se a porta já estiver em uso (outra instância aberta).

    panel: objeto com handle(method, path, body: dict, headers, raw: bytes) -> (status, content_type, bytes) | None
    """

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, status, ctype, data: bytes):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _foreign(self) -> bool:
            # bloqueia páginas de outros sites (Origin) e DNS rebinding (Host)
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            if host and host not in OWN_HOSTS and port == HOOK_PORT:
                return True
            return bool(origin) and origin.split("//")[-1] not in OWN_HOSTS | {f"127.0.0.1:{port}"}

        def _route(self, method):
            n = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(n) if n else b""
            raw = raw_body or b"{}"
            try:
                body = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            except Exception:
                body = {}
            path = self.path.split("?")[0]
            if self._foreign():
                return self._reply(403, "text/plain", b"forbidden")
            if method == "POST" and path in ("/stop", "/notify"):
                self._reply(200, "text/plain", b"ok")
                fn = on_stop if path == "/stop" else on_notify
                threading.Thread(target=fn, args=(body,), daemon=True).start()
                return
            if panel:
                try:
                    res = panel.handle(method, self.path, body, self.headers, raw_body)
                except Exception as e:
                    log.exception("Painel")
                    res = (500, "application/json", json.dumps({"erro": str(e)}).encode())
                if res:
                    return self._reply(*res)
            self._reply(404 if method == "GET" and path != "/ping" else 200, "text/plain", b"claudinho ok")

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_DELETE(self):
            self._route("DELETE")

        def do_PUT(self):
            self._route("PUT")

    class Srv(ThreadingHTTPServer):
        allow_reuse_address = False  # no Windows, reuse permitiria 2 instâncias na mesma porta
        daemon_threads = True

    srv = Srv(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True, name="hooks").start()
    log.info("Servidor local em 127.0.0.1:%s", port)
    return srv
