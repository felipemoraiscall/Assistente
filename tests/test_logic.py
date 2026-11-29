import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import claude_hook  # noqa: E402
import wake  # noqa: E402
from textutil import clean_for_speech, from_stop_payload, last_assistant_text, truncate  # noqa: E402

V = ["claudinho", "claudino", "cloudinho", "clodinho", "claudim"]


def a(t, s="media"):
    return wake.analyze(t, s, V)


def test_comando_no_inicio():
    r = a("Claudinho, abre o projeto de vendas.")
    assert r.action == "send" and r.command == "abre o projeto de vendas"


def test_interjeicao_antes():
    r = a("Ei Claudinho roda os testes")
    assert r.action == "send" and r.command == "roda os testes"


def test_so_o_nome():
    assert a("Claudinho?").action == "listen_next"


def test_vocativo_no_fim():
    r = a("faz o commit, Claudinho.")
    assert r.action == "send" and r.command == "faz o commit"


def test_conversa_normal_ignora():
    assert a("vamos almoçar daqui a pouco?").action == "ignore"
    assert a("a reunião foi boa").action == "ignore"


def test_falando_sobre_ele_e_duvida():
    assert a("ontem o Claudinho resolveu aquele bug").action == "ambiguous"


def test_transcricao_errada_e_duvida_ou_envio():
    assert a("Cláudio, abre o projeto").action in ("ambiguous", "ignore")
    assert a("Claudino, abre o terminal").action == "send"


def test_sensibilidade():
    assert a("Clodim, abre o terminal", "baixa").action != "send"


def test_sim_nao():
    assert wake.yes_no("Sim, pode mandar") == "sim"
    assert wake.yes_no("não, deixa") == "nao"
    assert wake.yes_no("hã?") is None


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


def test_artigo_vs_chamado():
    assert a("o Claudinho viu isso?").action == "ambiguous"
    assert a("Ô Claudinho, abre o navegador").action == "send"


def test_casos_do_log():
    r = a("E aí Claudinho? Caldeinho? Fala comigo? E aí Claudinho? Caldeinho? Fala comigo.")
    assert r.action == "send" and r.command == "Fala comigo", r
    r = a("Ei, Claudinho Ei, Claudinho Claudinho? Fala comigo")
    assert r.action == "send" and r.command == "Fala comigo", r
    assert a("Uai, Claudinho! Abre o terminal").action == "send"


def test_tarefa_ou_conversa():
    assert wake.looks_like_task("muda a cor do botão de login") is True
    assert wake.looks_like_task("roda os testes") is True
    assert wake.looks_like_task("qual a capital da Austrália?") is None
    assert wake.looks_like_task("tudo bem?") is False


def test_respostas_curtas():
    assert wake.yes_no("É.") == "sim"
    assert wake.yes_no("É comigo sim") == "sim"
    assert wake.yes_no("Bora.") == "sim"
    assert wake.yes_no("Não é não") == "nao"
