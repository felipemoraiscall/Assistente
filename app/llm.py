"""Modelo local via Ollama: decide se a fala é com o Claudinho e resume respostas longas."""
import json
import logging

import requests

log = logging.getLogger(__name__)

CLASSIFY_PROMPT = """Você filtra comandos de voz para um assistente chamado "Claudinho".
O microfone ouviu esta frase (pode ter erros de transcrição):
"{text}"

Decida se a pessoa está FALANDO COM o Claudinho pedindo algo (ex.: "Claudinho, abre o projeto"),
ou só falando SOBRE ele / conversando com outra pessoa (ex.: "o Claudinho fez aquilo ontem", "fala com o Cláudio").
Responda só em JSON: {{"dirigido": "sim" | "nao" | "incerto", "comando": "o pedido, sem o nome Claudinho"}}"""

SUMMARY_PROMPT = """Resuma em português, em no máximo 3 frases curtas e faladas (sem markdown, sem listas),
a resposta abaixo de um assistente de programação. Mantenha nomes e números importantes.

{text}"""


class LocalLLM:
    def __init__(self, cfg):
        self.cfg = cfg

    def _chat(self, prompt, as_json=False, timeout=25):
        body = {"model": self.cfg["ollama_model"], "stream": False,
                "messages": [{"role": "user", "content": prompt}],
                "options": {"temperature": 0.1}}
        if as_json:
            body["format"] = "json"
        r = requests.post(self.cfg["ollama_url"].rstrip("/") + "/api/chat", json=body, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"]

    def available(self) -> bool:
        if not self.cfg["use_ollama"]:
            return False
        try:
            requests.get(self.cfg["ollama_url"].rstrip("/") + "/api/tags", timeout=1.5).raise_for_status()
            return True
        except Exception:
            return False

    def classify(self, text: str) -> tuple[str, str]:
        """('sim'|'nao'|'incerto', comando). Sem Ollama -> 'incerto'."""
        if not self.available():
            return "incerto", ""
        try:
            data = json.loads(self._chat(CLASSIFY_PROMPT.format(text=text), as_json=True))
            d = str(data.get("dirigido", "incerto")).lower().replace("ã", "a")
            if d not in ("sim", "nao", "incerto"):
                d = "incerto"
            return d, str(data.get("comando", "")).strip()
        except Exception as e:
            log.warning("Ollama classify falhou: %s", e)
            return "incerto", ""

    def summarize(self, text: str) -> str | None:
        if not self.available():
            return None
        try:
            return self._chat(SUMMARY_PROMPT.format(text=text[:6000]), timeout=40).strip()
        except Exception as e:
            log.warning("Ollama summarize falhou: %s", e)
            return None
