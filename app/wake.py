"""Detecta se uma fala é dirigida ao Claudinho e extrai o comando.

Lógica pura (sem áudio), fácil de testar.
"""
import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

# limiar "certeza" por sensibilidade; abaixo dele (até -14) vira "dúvida"
THRESHOLDS = {"baixa": 90, "media": 82, "alta": 74}
DOUBT_MARGIN = 14
INTERJECTIONS = {"ei", "oi", "o", "ola", "hey", "ai", "fala", "opa", "olha", "bom", "dia", "tarde", "noite"}
YES = {"sim", "pode", "isso", "manda", "claro", "envia", "beleza", "exato", "certo", "uhum", "aham", "positivo", "ok", "okay", "pode mandar", "com certeza"}
# nomes reais parecidos: nunca contam como certeza, viram "dúvida"
LOOKALIKES = {"claudio", "claudia", "claude", "cloud", "clauder", "claudinei", "claudete"}
NO = {"nao", "deixa", "cancela", "esquece", "negativo", "errado"}


def normalize(word: str) -> str:
    w = unicodedata.normalize("NFD", word.lower())
    w = "".join(c for c in w if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", w)


@dataclass
class WakeResult:
    action: str           # ignore | send | listen_next | ambiguous
    score: float
    command: str
    text: str
    reason: str = ""


def _best_match(words_norm, variants):
    best = (0.0, -1, 1)  # score, index, n_tokens
    for i, w in enumerate(words_norm):
        if not w:
            continue
        cands = [(w, 1)]
        if i + 1 < len(words_norm):  # "clau dinho"
            cands.append((w + words_norm[i + 1], 2))
        for c, n in cands:
            for v in variants:
                s = fuzz.ratio(c, v)
                if s > best[0]:
                    best = (s, i, n)
    return best


def _clean_cmd(s: str) -> str:
    return s.strip().strip(",.;:!?-–— ").strip()


def analyze(text: str, sensitivity: str = "media", variants=None) -> WakeResult:
    variants = [normalize(v) for v in (variants or ["claudinho"])]
    thr = THRESHOLDS.get(sensitivity, THRESHOLDS["media"])
    low = thr - DOUBT_MARGIN
    text = (text or "").strip()
    words = text.split()
    norm = [normalize(w) for w in words]
    score, idx, n = _best_match(norm, variants)

    if idx >= 0 and "".join(norm[idx:idx + n]) in LOOKALIKES:
        score = min(score, thr - 1)

    if idx < 0 or score < low:
        return WakeResult("ignore", score, "", text, "sem palavra de ativação")

    before = words[:idx]
    after = words[idx + n:]
    cmd_after = _clean_cmd(" ".join(after))
    cmd_before = _clean_cmd(" ".join(before))
    # "o" sem acento é artigo ("o Claudinho fez..."); só "ô"/"ó" é chamado
    before_norm = [w for w, orig in zip(norm[:idx], words[:idx])
                   if w and not (w == "o" and orig.strip(",.!?").lower() == "o")]
    if len(before_norm) != len([w for w in norm[:idx] if w]):
        before_norm.append("<artigo>")
    at_start = all(w in INTERJECTIONS for w in before_norm) and len(before_norm) <= 3
    # vocativo no fim: "abre o projeto, Claudinho"
    at_end = not after and idx > 0 and words[idx - 1].endswith(",")

    if score >= thr and at_start:
        if cmd_after:
            return WakeResult("send", score, cmd_after, text, "chamado no início")
        return WakeResult("listen_next", score, "", text, "só o nome")
    if score >= thr and at_end and cmd_before:
        return WakeResult("send", score, cmd_before, text, "chamado no fim")

    guess = cmd_after if at_start or len(cmd_after) >= len(cmd_before) else cmd_before
    return WakeResult("ambiguous", score, guess, text,
                      "nome no meio da frase" if score >= thr else "parece o nome, mas não tenho certeza")


def yes_no(text: str) -> str | None:
    """'sim' | 'nao' | None (não entendeu)."""
    norm = [normalize(w) for w in (text or "").split()]
    joined = " ".join(norm)
    if any(w in NO for w in norm):
        return "nao"
    if any(w in YES for w in norm) or any(p in joined for p in YES if " " in p):
        return "sim"
    return None
