"""Carteira v32 do escritório: confere a regra de compra e venda com velas inventadas."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parents[1] / "app" / "escritorio" / "mesa-ao-vivo.html"

JS = r"""
const S0=()=>{const S=ctState();S.last=-1;return S};
const H=36e5,T0=Date.UTC(2026,0,1,13);          // 13h UTC = 10h de Brasília
function mk(n,f){const k={t:[],o:[],h:[],l:[],c:[]};for(let i=0;i<n;i++){const c=f(i);k.t.push(T0+i*H);k.o.push(c);k.h.push(c*1.001);k.l.push(c*.999);k.c.push(c)}return k}
const N=9000,buyAt=5000;                         // 5000 % 24 = 8 -> 18h UTC+... abre às 18h? ajustado abaixo
const hrOf=i=>ctHr(T0+i*H);let B0=buyAt;while(!(hrOf(B0)>=CT.H0&&hrOf(B0)<CT.H1))B0++;
const out={};
// 1) Bitcoin em alta, moeda rompe, fica 3000 horas parada (sem limite de tempo) e depois bate o alvo
{const K={BTC:mk(N,i=>100+i*.01),ETH:mk(N,i=>i<B0?100:i<B0+3000?103:120)};const S=S0();ctAdvance(S,K,T0+(B0+2999)*H);
 out.held=!!S.m.pos.ETH;out.sold0=S.m.n;ctAdvance(S,K,T0+(N-1)*H);const e=S.log.find(x=>!x.buy&&x.s==='ETH');out.why1=e&&e.why;out.g1=e&&e.g/e.cost}
// 2) rompe e cai: venda de proteção perto de -12%
{const K={BTC:mk(N,i=>100+i*.01),ETH:mk(N,i=>i<B0?100:i<B0+5?103:80)};const S=S0();ctAdvance(S,K,T0+(N-1)*H);const e=S.log.find(x=>!x.buy&&x.s==='ETH');out.why2=e&&e.why;out.g2=e&&e.g/e.cost}
// 3) Bitcoin em baixa: a carteira não compra, os robôs de baixa compram
{const K={BTC:mk(N,i=>200-i*.01),ETH:mk(N,i=>i<B0?100:103)};const S=S0();ctAdvance(S,K,T0+(N-1)*H);out.bearMain=Object.keys(S.m.pos).length+S.m.n;out.bearRob=S.bear.filter(b=>b.pos.ETH||b.n).length;out.books=S.books.length}
// 4) rompimento fora do horário não compra
{let B1=B0;while(hrOf(B1)>=CT.H0&&hrOf(B1)<CT.H1)B1++;const K={BTC:mk(N,i=>100+i*.01),ETH:mk(N,i=>i<B1?100:i===B1?103:100)};const S=S0();ctAdvance(S,K,T0+(N-1)*H);out.night=Object.keys(S.m.pos).length+S.m.n}
// 5) prova em duas etapas: 20 vendas boas não bastam; precisa de mais 20 novas boas
{const b=ctNew(12,12);b.n=20;b.w=15;b.gw=300;b.gl=-100;out.p1=ctProved(b);b.n=39;b.w=30;b.gw=600;out.p2=ctProved(b);b.n=40;b.w=31;out.p3=ctProved(b);
 const c=ctNew(12,12);c.n=20;c.w=15;c.gw=300;c.gl=-100;ctProved(c);c.n=40;c.w=20;c.gl=-500;out.p4=ctProved(c);out.p5=c.q0}
console.log(JSON.stringify(out));
"""


def core():
    s = PAGE.read_text(encoding="utf-8")
    a = s.index("// ---------- v32: carteira de tendência")
    b = s.index("// ao vivo: a cada hora fechada")
    return s[a:b]


@pytest.mark.skipif(shutil.which("node") is None, reason="precisa do node")
def test_regra_da_carteira(tmp_path):
    f = tmp_path / "ct.js"
    f.write_text(core() + JS, encoding="utf-8")
    r = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert r["held"] and r["sold0"] == 0          # 3000 horas comprada e não vendeu: sem limite de tempo
    assert r["why1"] == "alvo" and 0.11 < r["g1"] < 0.17   # alvo de +12% (a vela abriu acima: vende na abertura)
    assert r["why2"] == "prot" and -0.25 < r["g2"] < -0.12  # proteção (a vela abriu abaixo: vende na abertura)
    assert r["bearMain"] == 0 and r["bearRob"] == 40 and r["books"] == 40
    assert r["night"] == 0
    assert r["p1"] is False and r["p2"] is False and r["p3"] is True
    assert r["p4"] is False and r["p5"] is None   # falhou na confirmação: começa de novo


def test_sem_limite_de_tempo_na_pagina():
    s = PAGE.read_text(encoding="utf-8")
    assert "T-e.pos.t0>=e.pos.hold" not in s      # trader não vende mais por tempo
    assert "hold:NOLIM" in s and "hold=NOLIM" in s
    assert "mesa-bak-v31" in s                     # recomeço guarda cópia antes de zerar


@pytest.mark.skipif(shutil.which("node") is None, reason="precisa do node")
def test_fala_nao_diz_bitcoin_em_alta_na_baixa(tmp_path):
    import re
    s = PAGE.read_text(encoding="utf-8")
    rx = re.search(r"BTCUP=(/.*?/i),wrongBtc", s).group(1)
    js = "const R=" + rx + ";console.log(JSON.stringify([" + ",".join(
        "R.test(%s)" % json.dumps(x) for x in [
            "Tô de olho na região alta do Bitcoin.", "SAR parabólico no topo do Bitcoin, mano.",
            "O BTC tá subindo forte hoje.", "Bitcoin abaixo da média, a gente espera.",
            "A SOL tá em alta, mas não compro nada.", "O Bitcoin tá em baixa, véi."]) + "]))"
    f = tmp_path / "rx.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert out == [True, True, True, False, False, False]


@pytest.mark.skipif(shutil.which("node") is None, reason="precisa do node")
def test_fala_nao_inventa_preco_em_dolar(tmp_path):
    s = PAGE.read_text(encoding="utf-8")
    a = s.index("const numBR=")
    b = s.index("function stepTrader(e,dt){")
    ctx = "O Bitcoin está EM BAIXA: US$ 85.645, 6,2% abaixo da média de 200 dias (US$ 91.300). carteira US$ 5.000,00"
    falas = ["Litecoin US$1567, alta do dia 4%.", "Litecoin a US$ 40,10 hoje.", "Bitcoin em US$ 85.645, abaixo da média.",
             "A carteira segue em US$ 5.000,00.", "Sem preço, só esperando o sinal.", "O BTC vale 120 mil dólares."]
    js = "const M={LTC:{price:40.2}};" + s[a:b] + "console.log(JSON.stringify(" + json.dumps(falas) + ".map(f=>badUsd(f," + json.dumps(ctx) + "))))"
    f = tmp_path / "usd.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    assert out == [True, False, False, False, False, True]
