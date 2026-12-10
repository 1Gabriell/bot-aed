"""Fase 8: tarefa `djen_processo`, fluxo com IA, saída, índice, custos, CLI e API.

Sem rede: DJEN por `respx` com as fixtures sintéticas e IA por backend falso que monta a
resposta a partir da própria mensagem (trechos literais das comunicações).
"""
from __future__ import annotations

import copy
import csv
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.djen import cliente as cliente_mod
from app.djen import consulta as consulta_mod
from app.djen import fluxo as fluxo_djen
from app.djen import processo_cnj
from app.djen.consulta import consulta_oab, consulta_processo
from app.djen.fluxo import consultar
from app.djen.normalizar import agrupar_por_processo, normalizar_itens
from app.djen.schema import RelatorioDJEN
from app.nucleo import config
from app.nucleo.config import RAIZ
from app.nucleo.ia.backends import ErroIA, RespostaIA
from app.djen.tarefa import (
    EntradaProcesso,
    TarefaDjenProcesso,
    _norm,
    data_no_texto,
    montar_mensagem,
    verificar_relatorio,
)

from app.djen.render import texto_ultimo_ato

from ..fakes import BackendFalso

FIX = RAIZ / "tests" / "fixtures" / "djen"
HOJE = date(2026, 12, 10)
NUM = "1234567-33.2026.8.05.0001"
RE_COM = re.compile(r'<comunicacao id="(\d+)" data="([\d-]+)"[^>]*ativa="(sim|não)">\n(.*?)\n</comunicacao>', re.S)


def fixture(nome: str):
    return json.loads((FIX / f"{nome}.example.json").read_text(encoding="utf-8"))


def resp(corpo, status=200) -> httpx.Response:
    return httpx.Response(status, json=corpo, headers={"x-ratelimit-remaining": "19", "x-ratelimit-limit": "20"})


def _texto_do_bloco(bloco: str) -> str:
    linhas = [x for x in bloco.split("\n") if not x.startswith(("Partes: ", "Advogados: ", "Motivo do cancelamento: "))]
    return "\n".join(linhas)


def resposta_ia(user: str, **mudar) -> dict:
    """Resposta válida e conferível, montada a partir da mensagem enviada à IA."""
    numero = re.search(r"Processo: (\S+)", user).group(1)
    coms = [(int(i), d, a == "sim", _texto_do_bloco(b)) for i, d, a, b in RE_COM.findall(user)]
    itens, canceladas = [], []
    for cid, data, ativa, texto in coms:
        if not ativa:
            canceladas.append({"id": cid, "motivo": "duplicidade"})
            continue
        item = {"id": cid, "data": data, "ato": "intimacao_generica", "resumo": "Resumo da publicação.",
                "destinatarios": ["autora"], "providencia": None, "prazo": None, "prazo_legal_sugerido": None,
                "evento_agendado": None, "trecho": " ".join(texto.split())[:80]}
        if "20 de Janeiro de 2027" in texto:
            item["ato"] = "audiencia"
            item["evento_agendado"] = {"tipo": "Audiência de conciliação", "data": "2027-01-20", "hora": "09:30",
                                       "modalidade": "Telepresencial"}
        if "prazo de 5" in texto:
            item["providencia"] = "Juntar comprovante de residência."
            item["prazo"] = {"quantidade": 5, "unidade": "dias", "tipo": None}
            item["trecho"] = "no prazo de 5 (cinco) dias, juntar aos autos comprovante de residência"
        itens.append(item)
    ultimo = itens[-1] if itens else None
    base = {
        "processo": {"numero": numero, "tribunal": "TJBA", "orgao": None, "classe": None},
        "resumo_situacao": "Processo em andamento conforme as publicações.",
        "ultimo_ato": {"id": ultimo["id"], "data": ultimo["data"], "descricao": "Última publicação"} if ultimo else None,
        "comunicacoes": itens, "pontos_de_atencao": [{"descricao": "Avaliar recurso.", "nivel": "relevante"}],
        "comunicacoes_canceladas": canceladas, "limitacoes": [],
    }
    base.update(mudar)
    return base


class BackendDjen(BackendFalso):
    """Backend falso com `max_tokens`; `regras(user)` pode devolver texto bruto, dict ou levantar."""

    def __init__(self, store, regras=None):
        self.regras = regras
        self.max_tokens: list[int | None] = []
        super().__init__(self._gerar_texto, store)

    def _gerar_texto(self, system: str, user: str, modelo: str) -> str:
        r = self.regras(user) if self.regras else None
        if r is None:
            r = resposta_ia(user)
        return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)

    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA:
        self.max_tokens.append(max_tokens)
        return await super().gerar(system, user, modelo)


@pytest.fixture
def djen(settings, monkeypatch):
    s = settings.model_copy(update={"djen_intervalo_min_s": 0})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    monkeypatch.setattr(consulta_mod, "hoje_brasilia", lambda: HOJE)
    monkeypatch.setattr(cliente_mod, "_ritmo_processo", None)
    return s


def _mock(m, corpo):
    return m.get(url__startswith=config.get_settings().djen_base_url).mock(return_value=resp(corpo))


def _indice(s) -> list[dict]:
    with (s.dir_saidas / "indice.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _processo(nome="comunicacoes_processo"):
    return agrupar_por_processo(normalizar_itens(fixture(nome)["items"], "https://x/api/v1"))


# ---------- prompt e configuração ----------

def test_prompt_igual_a_especificacao():
    if not (RAIZ / "SISTEMA_DJEN.md").exists():
        pytest.skip("SISTEMA_DJEN.md ausente (projeto que importou só o código)")
    spec = (RAIZ / "SISTEMA_DJEN.md").read_text(encoding="utf-8")
    bloco = spec[spec.index("### 6.2 Prompt"):]
    texto = bloco[bloco.index("```text\n") + 8: bloco.index("\n```", bloco.index("```text\n"))]
    assert (RAIZ / "prompts" / "djen_processo_v1.md").read_text(encoding="utf-8").strip() == texto.strip()


def test_modelo_da_tarefa_djen(djen):
    from app.nucleo.ia.modelos import resolver

    r = resolver("djen_processo", settings=djen)
    assert (r.modelo, r.max_tokens_saida, r.versao_prompt) == ("claude-haiku-5-5", 6000, "djen_processo_v1")
    s = djen.model_copy(update={"llm_modelo_djen_processo": "sonnet"})
    assert resolver("djen_processo", settings=s).modelo == "claude-sonnet-5-5"
    assert resolver("relatorio_pagina", settings=s).modelo == "claude-haiku-5-5"  # só a tarefa DJEN mudou


# ---------- processo: JSON válido, relatório e conferência ----------

async def test_processo_ok_relatorio_completo(djen, store):
    ia = BackendDjen(store)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        r = await consultar(consulta_processo(NUM), backend=ia, store=store)
    assert r.status == "ok" and len(ia.chamadas) == 1 and ia.max_tokens == [6000]
    pasta = Path(r.pasta)
    assert sorted(p.name for p in pasta.iterdir()) == ["consulta.json", "fonte.json", "metadados.json",
                                                       "relatorio.json", "relatorio.md"]
    rel = json.loads((pasta / "relatorio.json").read_text())
    assert rel["status"] == "ok" and rel["falhas_verificacao"] == {k: 0 for k in rel["falhas_verificacao"]}
    itens = rel["relatorio"]["comunicacoes"]
    assert all(i["id_verificado"] and i["trecho_verificado"] and i["data_verificada"] for i in itens)
    assert next(i for i in itens if i["evento_agendado"])["evento_verificado"] is True
    assert next(i for i in itens if i["prazo"])["prazo_verificado"] is True
    md = (pasta / "relatorio.md").read_text()
    for trecho in ("# Processo 1234567-33.2026.8.05.0001 — TJBA", "## Situação", "## Próximos eventos",
                   "| 20/01/2027 | 09:30 | Audiência de conciliação | Telepresencial | 01/12/2026 (id 910001) |",
                   "## Providências e prazos mencionados", "*Prazo no texto: 5 dias (tipo não informado).*",
                   "## Linha do tempo", "## Comunicações canceladas", "Expedida em duplicidade",
                   "**Comunicações analisadas:** 3 de 4 (1 cancelada)", "datas-limite NÃO foram",
                   "certidao"):
        assert trecho in md, trecho
    assert "não conferido" not in md
    # a cancelada foi enviada com ativa="não"
    assert 'id="910003"' in ia.chamadas[0]["user"] and 'ativa="não"' in ia.chamadas[0]["user"]


@pytest.mark.parametrize("estrago,tipo", [
    (lambda r: r["comunicacoes"][0].update(id=999999), "id"),
    (lambda r: r["comunicacoes"][0].update(trecho="Intimação da parte autora para, no prazo de 5"), "trecho"),  # de outra
    (lambda r: r["comunicacoes"][0].update(data="2026-11-30"), "data"),
    (lambda r: r["comunicacoes"][0]["evento_agendado"].update(data="2027-02-20"), "evento"),
    (lambda r: r["comunicacoes"][0]["evento_agendado"].update(hora="10:30"), "evento"),
    (lambda r: r["comunicacoes"][1]["prazo"].update(quantidade=15), "prazo"),
    (lambda r: r["comunicacoes"].append({**r["comunicacoes"][1], "id": 910003, "data": "2026-12-05",
                                         "prazo": None, "providencia": None,
                                         "trecho": "Intimação expedida por engano."}), "cancelada"),
    (lambda r: r["ultimo_ato"].update(id=910003, data="2026-12-09"), "ultimo_ato"),
])
def test_cada_verificacao_marca_a_falha(djen, estrago, tipo):
    p = _processo()[0]
    user, enviadas = montar_mensagem(EntradaProcesso(p, "2026-12-10T13:00:00Z"))
    bruto = resposta_ia(user)
    estrago(bruto)
    rel = RelatorioDJEN.model_validate(bruto)
    ver = verificar_relatorio(rel, enviadas)
    assert ver.falhas[tipo] >= 1, ver.falhas
    assert sum(v for k, v in ver.falhas.items() if k != tipo) == 0, ver.falhas


async def test_falha_de_verificacao_aparece_no_relatorio(djen, store):
    def regras(user):
        r = resposta_ia(user)
        r["comunicacoes"][1]["prazo"]["quantidade"] = 15  # prazo inventado
        return r

    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        r = await consultar(consulta_processo(NUM), backend=BackendDjen(store, regras), store=store)
    md = Path(r.pasta, "relatorio.md").read_text()
    assert "*Prazo no texto: 15 dias (tipo não informado).* *(não conferido na publicação)*" in md
    assert "prazo não localizado no texto: 1" in md
    assert r.metadados["ia"]["falhas_verificacao"]["prazo"] == 1


def test_verificacao_aceita_formatos_de_data_e_hora():
    from app.djen.tarefa import data_no_texto, hora_no_texto, ler_data, ler_hora, prazo_no_texto

    t = "designada para 20.01.2027, as 9h30; outra em 05 de marco 2027 as 14:00 h. prazo de quinze (15) dias"
    assert data_no_texto(ler_data("20/01/2027"), t) and data_no_texto(ler_data("5 de março de 2027"), t)
    assert hora_no_texto(*ler_hora("09:30"), t) and hora_no_texto(*ler_hora("14h"), t)
    assert not hora_no_texto(*ler_hora("10:30"), t)
    assert prazo_no_texto(15, t) and not prazo_no_texto(10, t)
    assert prazo_no_texto(15, "no prazo de quinze dias") and not prazo_no_texto(15, "valor de 15 reais")


# ---------- nova tentativa, erro de formato e erro da IA ----------

async def test_json_invalido_nova_tentativa(djen, store):
    vezes = {"n": 0}

    def regras(user):
        vezes["n"] += 1
        return "não é JSON" if vezes["n"] == 1 else None

    ia = BackendDjen(store, regras)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        r = await consultar(consulta_processo(NUM), backend=ia, store=store)
    assert r.status == "ok" and r.metadados["ia"]["tentativas"] == 2 and len(ia.chamadas) == 2
    assert "<erro_de_validacao>" in ia.chamadas[1]["user"]
    # custo do processo inclui a nova tentativa e bate com llm_calls
    llm = store.chamadas_llm(r.trace_id)
    assert len(llm) == 2
    assert r.metadados["custo_total_usd"] == pytest.approx(sum(x["cost_usd"] for x in llm))


async def test_erro_formato_e_erro_ia_nao_derrubam_os_outros(djen, store):
    def regras(user):
        if "7654321-76.2025.8.05.0080" in user:
            return "nunca JSON"
        if "1111111-65.2026.5.05.0011" in user:
            raise ErroIA("claude CLI indisponível")
        return None

    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_oab"))
        r = await consultar(consulta_oab("99999", "BA"), backend=BackendDjen(store, regras), store=store)
    assert r.status == "com_falhas"
    st = {p["numero"]: p["status"] for p in r.processos}
    assert st == {NUM: "ok", "7654321-76.2025.8.05.0080": "erro_formato", "1111111-65.2026.5.05.0011": "erro_ia"}
    pasta = Path(r.pasta)
    erro_fmt = pasta / "processos" / "7654321-76.2025.8.05.0080"
    assert (erro_fmt / "resposta_bruta_ia.txt").read_text().count("nunca JSON") == 2
    assert "não veio no formato" in (erro_fmt / "relatorio.md").read_text()
    md_ia = (pasta / "processos" / "1111111-65.2026.5.05.0011" / "relatorio.md").read_text()
    assert "claude CLI indisponível" in md_ia and "sem interpretação" in md_ia
    resumo = (pasta / "resumo.md").read_text()
    assert "erro_formato" in resumo and "erro_ia" in resumo


# ---------- corte por tamanho ----------

def test_corte_mantem_as_mais_recentes_inteiras(djen):
    p = _processo()[0]
    tarefa = TarefaDjenProcesso()
    user, prep = tarefa.montar_mensagem(EntradaProcesso(p, "x", max_tokens_entrada=1200, caracteres_por_token=1.5))
    ids = prep.detalhes["ids_enviados"]
    assert prep.parcial and prep.detalhes["omitidas"] >= 1
    assert ids == sorted(c.id for c in p.comunicacoes)[-len(ids):]  # as mais recentes
    assert "(mais antigas omitidas: sim)" in user and f"Comunicações enviadas: {len(ids)} de 4" in user
    for c in p.comunicacoes:  # cada comunicação entra inteira ou não entra
        assert (c.texto in user) == (c.id in ids)
    # a mais recente entra sempre, mesmo acima do limite
    _, prep2 = tarefa.montar_mensagem(EntradaProcesso(p, "x", max_tokens_entrada=10))
    assert prep2.detalhes["ids_enviados"] == [910004]


async def test_corte_aparece_no_relatorio(djen, store, monkeypatch):
    s = djen.model_copy(update={"djen_max_tokens_entrada_processo": 1200})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        r = await consultar(consulta_processo(NUM), backend=BackendDjen(store), store=store)
    assert r.processos[0]["status"] == "parcial"
    md = Path(r.pasta, "relatorio.md").read_text()
    assert "omitida" in md and "não foram enviadas à IA por tamanho" in md


# ---------- consulta vazia, limite de processos, pastas e índice ----------

async def test_consulta_vazia_sem_ia(djen, store):
    ia = BackendDjen(store)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_vazio"))
        r = await consultar(consulta_processo(NUM), backend=ia, store=store)
    assert r.status == "vazio" and ia.chamadas == []
    md = Path(r.pasta, "relatorio.md").read_text()
    assert "Nada publicado" in md and "--sem-ia" not in md
    assert store.chamadas_llm(r.trace_id) == []
    assert _indice(djen)[-1]["status"] == "vazio"


def _oab_com_processos(n: int) -> dict:
    base = fixture("comunicacoes_oab")["items"][1]
    itens = []
    for k in range(n):
        seq = f"{2000000 + k:07d}"
        dv = processo_cnj.gerar_dv(seq, "2026", "8", "05", "0001")
        it = copy.deepcopy(base)
        it.update(id=700000 + k, hash=f"H{k}", numero_processo=f"{seq}{dv}20268050001",
                  numeroprocessocommascara=f"{seq}-{dv}.2026.8.05.0001",
                  data_disponibilizacao=f"2026-11-{(k % 28) + 1:02d}")
        itens.append(it)
    return {"status": "success", "count": n, "items": itens}


async def test_oab_com_25_processos_analisa_20_e_lista_5(djen, store):
    ia = BackendDjen(store)
    with respx.mock() as m:
        _mock(m, _oab_com_processos(25))
        r = await consultar(consulta_oab("99999", "BA", desde="2026-11-10", ate="2026-12-09"), backend=ia, store=store)
    assert len(ia.chamadas) == 20 and r.metadados["ia"]["processos_analisados"] == 20
    assert r.metadados["ia"]["nao_analisados"] == 5
    assert [p["status"] for p in r.processos].count("nao_analisado") == 5
    datas_analisadas = [p["ultima_data"] for p in r.processos if p["status"] != "nao_analisado"]
    datas_fora = [p["ultima_data"] for p in r.processos if p["status"] == "nao_analisado"]
    assert min(datas_analisadas) >= max(datas_fora)  # ficaram de fora os menos recentes
    resumo = Path(r.pasta, "resumo.md").read_text()
    assert "## Não analisados" in resumo and resumo.count("limite de 20 processos") == 5


async def test_oab_pastas_indice_trace_e_custos(djen, store):
    from app.__main__ import main

    ia = BackendDjen(store)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_oab"))
        r = await consultar(consulta_oab("99999", "BA"), backend=ia, store=store)
    pasta = Path(r.pasta)
    assert pasta.name.endswith("_djen_oab_BA99999")
    assert sorted(p.name for p in pasta.iterdir()) == ["consulta.json", "metadados.json", "processos", "resumo.md"]
    procs = sorted((pasta / "processos").iterdir())
    assert len(procs) == 3
    for p in procs:
        assert sorted(x.name for x in p.iterdir()) == ["fonte.json", "metadados.json", "relatorio.json", "relatorio.md"]

    # mesmo trace_id para a fonte e as tarefas
    ext = store.chamadas_externas(r.trace_id)
    llm = store.chamadas_llm(r.trace_id)
    assert {x["agent_name"] for x in ext} == {"fonte_djen"} and {x["agent_name"] for x in llm} == {"djen_processo"}
    assert len(llm) == 3 and len({x["agent_run_id"] for x in llm}) == 3
    assert {x["feature"] for x in llm} == {"djen_oab"} and {x["feature"] for x in ext} == {"djen_oab"}

    # custos: processo = soma do seu agent_run_id; consulta = soma do trace; custos --por fluxo igual
    for p in procs:
        mp = json.loads((p / "metadados.json").read_text())
        soma = sum(x["cost_usd"] for x in llm if x["agent_run_id"] == mp["agent_run_id"])
        assert mp["custo_total_usd"] == pytest.approx(soma) and soma > 0
        assert mp["trace_id"] == r.trace_id and mp["ia"]["modelo"] == "claude-haiku-5-5"
    meta = json.loads((pasta / "metadados.json").read_text())
    total = sum(x["cost_usd"] for x in llm)
    assert meta["custo_total_usd"] == pytest.approx(total)
    assert meta["ia"]["custo_medio_por_processo_usd"] == pytest.approx(total / 3)
    por_fluxo = [x for x in store.custos(por="fluxo") if x["chave"] == "djen_oab"]
    assert sum(x["custo_usd"] for x in por_fluxo if x["tipo"] == "ia") == pytest.approx(total)
    assert sum(x["chamadas"] for x in por_fluxo if x["tipo"] == "externo") == 1
    assert main(["custos", "--por", "fluxo"]) == 0

    # índice: 3 linhas de processo + 1 de resumo, com as colunas novas no fim
    linhas = _indice(djen)
    with (djen.dir_saidas / "indice.csv").open(encoding="utf-8") as f:
        assert next(csv.reader(f))[-2:] == ["fluxo", "consulta"]
    assert [x["fluxo"] for x in linhas] == ["djen_oab"] * 4
    assert sorted(x["consulta"] for x in linhas[:3]) == ["processo:1111111-65...", "processo:1234567-33...",
                                                         "processo:7654321-76..."]
    assert linhas[3]["consulta"] == "oab:BA:***99" and float(linhas[3]["custo_total_usd"]) == pytest.approx(total)
    assert all("99999" not in x["consulta"] for x in linhas)  # a coluna consulta não leva a OAB inteira


async def test_indice_antigo_e_arquivado(djen, store):
    djen.dir_saidas.mkdir(parents=True)
    antigo = "gerado_em,url,status,relevancia_juridica,tokens_jina,jina_do_cache,modelo,tokens_ia_entrada," \
             "tokens_ia_saida,custo_total_usd,pasta\n2026-12-09T00:00:00Z,https://x/,ok,,1,True,m,1,1,0,p\n"
    (djen.dir_saidas / "indice.csv").write_text(antigo)
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        await consultar(consulta_processo(NUM), backend=BackendDjen(store), store=store)
    arquivados = list(djen.dir_saidas.glob("indice_ate_*.csv"))
    assert len(arquivados) == 1 and arquivados[0].read_text() == antigo
    linhas = _indice(djen)
    assert len(linhas) == 1 and linhas[0]["fluxo"] == "djen_processo" and linhas[0]["consulta"] == "processo:1234567-33..."


async def test_pagina_web_grava_fluxo_no_indice(djen, store):
    pipeline = pytest.importorskip("app.web.fluxo", reason="parte web ausente")
    from scripts.seed import semear

    from ..fakes import relatorio_valido

    semear()
    await pipeline.analisar_url("https://example.com", backend=BackendFalso([relatorio_valido()], store))
    assert _indice(djen)[-1]["fluxo"] == "pagina_web" and _indice(djen)[-1]["consulta"] == ""


# ---------- CLI e API ----------

def test_cli_processo_com_ia(djen, store, capsys, monkeypatch):
    from app.__main__ import main

    monkeypatch.setattr(fluxo_djen, "criar_backend", lambda *a, **k: BackendDjen(store))
    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        assert main(["djen", "processo", NUM]) == 0
        assert main(["djen", "processo", NUM, "--modelo", "gpt-x"]) == 2
    out = capsys.readouterr().out
    assert "[ok]" in out and "IA claude-haiku-5-5: 1 processo(s)" in out and "[ok]:" in out
    assert "Modelo de IA inválido" in out


def test_api_djen(djen, store, monkeypatch):
    from app.api import app

    monkeypatch.setattr(fluxo_djen, "criar_backend", lambda *a, **k: BackendDjen(store))
    cli = TestClient(app)
    with respx.mock(assert_all_called=False) as m:
        _mock(m, fixture("comunicacoes_oab"))
        r = cli.post("/djen/oab", json={"numero_oab": "99999", "uf_oab": "BA", "max_processos": 2})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["status"] == "ok" and j["fluxo"] == "djen_oab" and len(j["processos"]) == 3
        assert [p["status"] for p in j["processos"]].count("nao_analisado") == 1
        assert j["custos"]["total_usd"] > 0
        assert cli.post("/djen/processo", json={"numero_processo": NUM, "sem_ia": True}).json()["status"] == "ok"
        assert cli.post("/djen/processo", json={"numero_processo": "1234567-34.2026.8.05.0001"}).status_code == 422
        assert cli.post("/djen/parte", json={"nome_parte": "Maria", "sigla_tribunal": "TJBA",
                                             "desde": "2026-11-01", "ate": "2026-11-30"}).status_code == 422
        assert cli.post("/djen/processo", json={"numero_processo": NUM, "modelo": "gpt-x"}).status_code == 422


async def test_publicacoes_fora_da_linha_do_tempo_sao_avisadas(djen, store):
    # Fase 9: processo com mais publicações do que a IA listou (limite de 15 itens)
    def regras(user):
        r = resposta_ia(user)
        r["comunicacoes"] = r["comunicacoes"][-1:]  # a IA listou só a mais recente
        return r

    with respx.mock() as m:
        _mock(m, fixture("comunicacoes_processo"))
        r = await consultar(consulta_processo(NUM), backend=BackendDjen(store, regras), store=store)
    md = Path(r.pasta, "relatorio.md").read_text()
    assert "2 publicação(ões) enviada(s) à IA não aparece(m) na linha do tempo" in md
    assert "a mais antiga delas é de 01/12/2026" in md


def test_data_com_numero_por_extenso_entre_parenteses():
    # Fase 9: "dia 5 ( cinco ) de abril de 2027" era falso negativo na conferência do evento
    t = _norm("designada para o dia 5 ( cinco ) de abril de 2027, às 14:40 horas")
    assert data_no_texto(date(2027, 4, 5), t)
    assert not data_no_texto(date(2027, 4, 6), t)


def test_ultimo_ato_com_data_do_ato_citada_no_texto(djen):
    # Fase 9: a IA deu a data do ato (presente no texto: "08 de dezembro de 2026"), não a da publicação
    p = _processo()[0]
    user, enviadas = montar_mensagem(EntradaProcesso(p, "2026-12-10T13:00:00Z"))
    bruto = resposta_ia(user)
    bruto["ultimo_ato"].update(id=910004, data="2026-12-08")
    rel = RelatorioDJEN.model_validate(bruto)
    assert verificar_relatorio(rel, enviadas).falhas["ultimo_ato"] == 0
    assert rel.ultimo_ato.verificado is True and rel.ultimo_ato.data_publicacao == "2026-12-09"
    assert texto_ultimo_ato(rel.ultimo_ato).startswith("publicado em 09/12/2026 (ato de 08/12/2026) — ")

    bruto["ultimo_ato"].update(data="2026-11-02")  # data que não está no texto
    rel2 = RelatorioDJEN.model_validate(bruto)
    assert verificar_relatorio(rel2, enviadas).falhas["ultimo_ato"] == 1
