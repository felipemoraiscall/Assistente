"""Ponte do servidor local (127.0.0.1) para a Binance e o Ollama.

A página do escritório roda no navegador; algumas chamadas (API assinada da Binance,
Ollama) esbarram em CORS/origem. Pelo app elas viram chamadas locais, sem CORS:

  /api/status                 -> {"app": "ARK Trader", "version": ..., "local": true}
  /api/binance/<caminho>      -> https://api.binance.com/<caminho>
  /api/binance-demo/<caminho> -> https://demo-api.binance.com/<caminho>
  /api/binance-data/<caminho> -> https://data-api.binance.vision/<caminho>
  /api/ollama/<caminho>       -> http://127.0.0.1:11434/<caminho>
  Apelidos usados pela página v17: /api/binance/pub/ (data-api), /api/binance/demo/ (demo-api),
  /api/binance/live/ (api.binance.com).

Repassa método, query, corpo e só os cabeçalhos Content-Type e X-MBX-APIKEY.
Nunca registra query, corpo nem a chave (a query assinada leva a assinatura).
"""
import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

TARGETS = {
    "binance": "https://api.binance.com",
    "binance-demo": "https://demo-api.binance.com",
    "binance-data": "https://data-api.binance.vision",
    "ollama": "http://127.0.0.1:11434",
}
ALIASES = {"pub": "binance-data", "demo": "binance-demo", "live": "binance"}
FORWARD_HEADERS = ("Content-Type", "X-MBX-APIKEY")
METHODS = {"GET", "POST", "PUT", "DELETE"}
MAX_BYTES = 50 * 1024 * 1024


def _json(status, obj):
    return status, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8")


def handle(method: str, raw_path: str, headers, raw: bytes, status_info: dict) -> tuple | None:
    """Retorna (status, content_type, bytes) ou None se o caminho não for /api/."""
    path, _, query = raw_path.partition("?")
    if not path.startswith("/api/"):
        return None
    if path == "/api/status":
        return _json(200, {"app": "ARK Trader", "local": True, "ws": False, **status_info})
    parts = path[len("/api/"):].split("/", 1)
    if parts[0] == "binance" and len(parts) > 1:
        sub, _, after = parts[1].partition("/")
        if sub in ALIASES:
            parts = [ALIASES[sub], after]
    target = TARGETS.get(parts[0])
    rest = parts[1] if len(parts) > 1 else ""
    if not target or method not in METHODS or ".." in rest or rest.startswith("/"):
        return _json(404, {"erro": "caminho não permitido", "error": "caminho não permitido"})
    url = f"{target}/{rest}" + (f"?{query}" if query else "")
    fwd = {"User-Agent": "ARK-Trader"}
    for h in FORWARD_HEADERS:
        v = headers.get(h) if headers else None
        if v:
            fwd[h] = v
    timeout = 300 if parts[0] == "ollama" else 30
    req = urllib.request.Request(url, data=raw if method in ("POST", "PUT") else None, method=method, headers=fwd)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", "application/octet-stream"), r.read(MAX_BYTES)
    except urllib.error.HTTPError as e:  # erro da própria Binance/Ollama: repassa como veio
        body = e.read(MAX_BYTES)
        log.info("Ponte %s %s/%s -> %s", method, parts[0], rest, e.code)
        return e.code, e.headers.get("Content-Type", "application/json"), body
    except Exception as e:
        log.warning("Ponte %s %s/%s falhou: %s", method, parts[0], rest, type(e).__name__)
        msg = "Ollama não está aberto neste computador" if parts[0] == "ollama" else "sem conexão com a Binance"
        return _json(502, {"erro": msg, "error": msg, "detalhe": type(e).__name__})
