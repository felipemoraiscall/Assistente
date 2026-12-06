"""Extrai a última resposta do Claude Code e limpa o texto para ser falado."""
import json
import re
from pathlib import Path


def _text_blocks(content):
    if isinstance(content, str):
        return [content]
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text" and b.get("text"):
            out.append(b["text"])
    return out


def _is_real_user_prompt(msg) -> bool:
    content = (msg or {}).get("content")
    if isinstance(content, str):
        return True
    return any(isinstance(b, dict) and b.get("type") == "text" for b in content or [])


def last_assistant_text(transcript_path: str) -> str:
    """Última mensagem de texto do assistente depois do último prompt do usuário."""
    p = Path(transcript_path)
    if not p.exists():
        return ""
    last = ""
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = e.get("type")
        msg = e.get("message") or {}
        if t == "user" and _is_real_user_prompt(msg) and not e.get("isMeta"):
            last = ""
        elif t == "assistant":
            texts = _text_blocks(msg.get("content"))
            if texts:
                last = "\n".join(texts)
    return last.strip()


def from_stop_payload(payload: dict) -> str:
    txt = payload.get("last_assistant_message")
    if isinstance(txt, dict):
        txt = "\n".join(_text_blocks(txt.get("content")))
    if txt:
        return str(txt).strip()
    tp = payload.get("transcript_path")
    return last_assistant_text(tp) if tp else ""


def clean_for_speech(md: str) -> str:
    s = md or ""
    s = re.sub(r"```.*?```", " (trecho de código na tela) ", s, flags=re.S)
    s = re.sub(r"`([^`]*)`", r"\1", s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"https?://\S+", " link ", s)
    s = re.sub(r"^\s{0,3}#{1,6}\s*", "", s, flags=re.M)
    s = re.sub(r"^\s*[-*+]\s+", "", s, flags=re.M)
    s = re.sub(r"^\s*\|?[\s:-]+\|[\s|:-]*$", "", s, flags=re.M)  # separador de tabela
    s = s.replace("|", ", ")
    s = re.sub(r"(\*\*|__|\*|_|~~)", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\s*\n\s*", "\n", s)
    lines = [ln.strip() for ln in s.split("\n") if ln.strip()]
    out = []
    for ln in lines:  # garante pausa entre linhas
        out.append(ln if ln[-1] in ".!?:;," else ln + ".")
    return " ".join(out).strip()


def truncate(s: str, max_chars: int) -> tuple[str, bool]:
    if len(s) <= max_chars:
        return s, False
    cut = s[:max_chars]
    m = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if m > max_chars * 0.4:
        cut = cut[: m + 1]
    return cut.strip(), True


def chunk_text(text: str, max_chars: int = 400) -> list[str]:
    """Junta frases em trechos de até max_chars (o 1º é curto para começar a falar logo)."""
    out, cur = [], ""
    limit = 160
    for sent in [x for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]:
        while len(sent) > max_chars:  # frase gigante sem pontuação
            cut = sent.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            if cur:
                out.append(cur)
                cur = ""
            out.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if cur and len(cur) + 1 + len(sent) > limit:
            out.append(cur)
            cur, limit = sent, max_chars
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        out.append(cur)
    return out
