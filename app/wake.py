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
INTERJECTIONS = {"ei", "oi", "o", "ola", "hey", "hei", "ai", "eai", "eae", "uai", "psiu", "alo", "fala", "opa", "olha", "bom", "dia", "tarde", "noite"}
YES = {"sim", "pode", "isso", "manda", "claro", "envia", "beleza", "exato", "certo", "uhum", "aham", "positivo", "ok", "okay",
       "bora", "vai", "simbora", "correto", "comigo", "pode mandar", "com certeza", "e sim", "e isso"}
LEAD_FILLERS = {"ei", "oi", "o", "e", "ai", "eai", "eae", "uai", "hey", "hei", "psiu", "alo", "opa"}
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


def _dedupe(text: str) -> str:
    """O Whisper às vezes repete a frase inteira ("X? X?"): fica com uma só."""
    words = text.split()
    for k in range(len(words) // 2, 1, -1):
        a = [normalize(w) for w in words[:k]]
        if a == [normalize(w) for w in words[k:2 * k]]:
            return " ".join(words[:k] + words[2 * k:])
    return text


def _strip_lead(words, variants, low):
    """Tira do começo do comando chamados repetidos: "Claudinho? Caldeinho? Fala comigo"."""
    while words:
        w = normalize(words[0])
        if not w or w in LEAD_FILLERS or max(fuzz.ratio(w, v) for v in variants) >= low:
            words = words[1:]
        else:
            break
    return words


def analyze(text: str, sensitivity: str = "media", variants=None) -> WakeResult:
    variants = [normalize(v) for v in (variants or ["claudinho"])]
    thr = THRESHOLDS.get(sensitivity, THRESHOLDS["media"])
    low = thr - DOUBT_MARGIN
    text = _dedupe((text or "").strip())
    words = text.split()
    norm = [normalize(w) for w in words]
    score, idx, n = _best_match(norm, variants)

    if idx >= 0 and "".join(norm[idx:idx + n]) in LOOKALIKES:
        score = min(score, thr - 1)

    if idx < 0 or score < low:
        return WakeResult("ignore", score, "", text, "sem palavra de ativação")

    before = words[:idx]
    after = _strip_lead(words[idx + n:], variants, low)
    cmd_after = _clean_cmd(" ".join(after))
    cmd_before = _clean_cmd(" ".join(before))
    # "o" sem acento é artigo ("o Claudinho fez..."); só "ô"/"ó" é chamado
    before_norm = []
    for i, (w, orig) in enumerate(zip(norm[:idx], words[:idx])):
        if not w or (w == "e" and i + 1 < idx and norm[i + 1] == "ai"):  # "E aí"
            continue
        before_norm.append("<artigo>" if w == "o" and orig.strip(",.!?").lower() == "o" else w)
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
    if (text or "").strip().lower().startswith("é"):  # "É." / "É, manda"
        return "sim"
    return None


TASK_VERBS = {"muda", "mude", "troca", "troque", "cria", "crie", "faz", "faca", "roda", "rode", "abre", "abra",
              "corrige", "corrija", "arruma", "arrume", "conserta", "adiciona", "adicione", "coloca", "coloque",
              "remove", "remova", "tira", "apaga", "apague", "deleta", "implementa", "implemente", "instala",
              "atualiza", "atualize", "commita", "sobe", "suba", "publica", "testa", "teste", "executa", "execute",
              "gera", "gere", "escreve", "escreva", "edita", "edite", "renomeia", "refatora", "revisa", "revise",
              "verifica", "verifique", "analisa", "analise", "manda", "envia", "continua", "continue", "aumenta",
              "diminui", "deixa", "bota", "inclui", "liga", "desliga", "salva", "pesquisa", "procura", "busca"}
TASK_WORDS = {"botao", "arquivo", "codigo", "projeto", "app", "aplicativo", "tela", "pagina", "funcao", "erro",
              "bug", "commit", "teste", "testes", "build", "deploy", "site", "repositorio", "pasta", "terminal",
              "branch", "pr", "componente", "layout", "cor", "fonte", "banco", "api", "script", "claude"}
QUESTION_STARTS = {"qual", "quais", "quanto", "quantos", "quantas", "quando", "onde", "quem", "como", "porque",
                   "por", "o", "que", "voce", "me", "conta", "sabe", "tudo", "beleza", "bom", "boa", "oi"}


def looks_like_task(cmd: str) -> bool | None:
    """True = claramente tarefa p/ o Claude; False = parece conversa; None = não sei (pergunta ao modelo local)."""
    norm = [normalize(w) for w in (cmd or "").split()]
    norm = [w for w in norm if w]
    if not norm:
        return None
    if norm[0] in TASK_VERBS or any(w in TASK_WORDS for w in norm):
        return True
    if norm[0] in QUESTION_STARTS or cmd.strip().endswith("?"):
        return None if len(norm) > 2 else False
    return None
