"""Modelo local via Ollama: decide se a fala é com o Claudinho, responde rápido e conversa."""
import json
import logging
import time

import requests

log = logging.getLogger(__name__)

ROUTE_PROMPT = """Você é o Claudinho, assistente de voz do usuário. O microfone ouviu (pode ter erros de transcrição):
"{text}"

1) "dirigido": a pessoa está FALANDO COM o Claudinho ("sim"), só falando SOBRE ele ou com outra pessoa ("nao"), ou não dá para saber ("incerto")?
2) "tipo": "tarefa" se é um pedido para o Claude Code fazer no computador/código/projeto/app (criar, mudar, corrigir, rodar, abrir, explicar código, ver status do projeto...). "conversa" se é papo, pergunta geral ou de conhecimento que você mesmo responde.
3) "comando": o pedido limpo, sem o nome Claudinho.
4) "resposta": se tarefa, uma frase curtíssima confirmando (ex.: "Beleza, mandei pro Claude mudar o botão."). Se conversa, deixe vazio.
Responda só JSON: {{"dirigido": "...", "tipo": "...", "comando": "...", "resposta": "..."}}"""

CHAT_SYSTEM = """Você é o Claudinho, assistente de voz do usuário, falando em português do Brasil.
Responda de forma curta e natural, como numa conversa falada: no máximo 3 frases, sem markdown, sem listas, sem emojis.
Se o pedido for algo para fazer no computador ou no código, diga que vai mandar para o Claude."""

SUMMARY_PROMPT = """Resuma em português, em no máximo 3 frases curtas e faladas (sem markdown, sem listas),
a resposta abaixo de um assistente de programação. Mantenha nomes e números importantes.

{text}"""


class LocalLLM:
    def __init__(self, cfg):
        self.cfg = cfg
        self._ok_until = 0.0
        self.status = ""          # texto para a bandeja/log quando não está disponível
        self.history = []         # conversa local recente

    # ---------------------------------------------------------------- base
    def _url(self, path):
        return self.cfg["ollama_url"].rstrip("/") + path

    def _options(self):
        opts = {"temperature": 0.2, "num_ctx": 2048}
        if self.cfg["llm_device"] == "cpu":
            opts["num_gpu"] = 0      # nenhuma camada na placa de vídeo: roda no processador + RAM
        elif self.cfg["llm_device"] == "gpu":
            opts["num_gpu"] = 999    # o máximo que couber na placa de vídeo
        return opts

    def _body(self, messages, **extra):
        return {"model": self.cfg["ollama_model"], "messages": messages,
                "keep_alive": self.cfg["ollama_keep_alive"], "options": self._options(), **extra}

    def available(self) -> bool:
        if not self.cfg["use_ollama"]:
            self.status = "desligado nas configurações"
            return False
        if time.time() < self._ok_until:
            return True
        try:
            tags = requests.get(self._url("/api/tags"), timeout=1.5).json()
        except Exception:
            self.status = "Ollama não está aberto"
            return False
        want = self.cfg["ollama_model"]
        names = {m.get("name", "") for m in tags.get("models", [])}
        if want not in names and f"{want}:latest" not in names:
            self.status = f"modelo {want} não baixado (rode: ollama pull {want})"
            return False
        self.status = ""
        self._ok_until = time.time() + 60
        return True

    def _chat(self, prompt, as_json=False, timeout=30):
        extra = {"stream": False}
        if as_json:
            extra["format"] = "json"
        r = requests.post(self._url("/api/chat"),
                          json=self._body([{"role": "user", "content": prompt}], **extra), timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]

    def warm(self):
        """Carrega o modelo na memória enquanto você ainda está falando."""
        if not self.available():
            return
        try:
            requests.post(self._url("/api/generate"), timeout=20,
                          json={"model": self.cfg["ollama_model"], "keep_alive": self.cfg["ollama_keep_alive"],
                                "options": self._options()})
        except Exception:
            pass

    # ---------------------------------------------------------------- tarefas
    def route(self, text: str) -> dict:
        """{'dirigido','tipo','comando','resposta'}; sem Ollama -> dirigido 'incerto', tipo 'tarefa'."""
        fallback = {"dirigido": "incerto", "tipo": "tarefa", "comando": "", "resposta": ""}
        if not self.available():
            return fallback
        try:
            data = json.loads(self._chat(ROUTE_PROMPT.format(text=text), as_json=True))
        except Exception as e:
            log.warning("Ollama route falhou: %s", e)
            self._ok_until = 0
            return fallback
        out = dict(fallback)
        d = str(data.get("dirigido", "incerto")).lower().replace("ã", "a")
        out["dirigido"] = d if d in ("sim", "nao", "incerto") else "incerto"
        out["tipo"] = "conversa" if str(data.get("tipo", "")).lower().startswith("conv") else "tarefa"
        out["comando"] = str(data.get("comando", "")).strip()
        out["resposta"] = str(data.get("resposta", "")).strip()
        return out

    def classify(self, text: str) -> tuple[str, str]:
        r = self.route(text)
        return r["dirigido"], r["comando"]

    def chat_stream(self, text: str):
        """Gera a resposta em pedaços (para falar enquanto gera)."""
        msgs = [{"role": "system", "content": CHAT_SYSTEM}, *self.history[-8:], {"role": "user", "content": text}]
        full = []
        with requests.post(self._url("/api/chat"), json=self._body(msgs, stream=True),
                           stream=True, timeout=60) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                piece = d.get("message", {}).get("content", "")
                if piece:
                    full.append(piece)
                    yield piece
                if d.get("done"):
                    break
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": "".join(full)}]
        self.history = self.history[-12:]

    def summarize(self, text: str) -> str | None:
        if not self.available():
            return None
        try:
            return self._chat(SUMMARY_PROMPT.format(text=text[:6000]), timeout=40).strip()
        except Exception as e:
            log.warning("Ollama summarize falhou: %s", e)
            return None
