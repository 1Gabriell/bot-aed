"""Fase 1: preços, contexto de agentes, armazenamento e guarda de orçamento do Jina."""
from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.nucleo.usage import context
from app.web.orcamento import GuardaOrcamentoJina, OrcamentoJinaEsgotado
from app.nucleo.usage.pricing import (
    ModeloDesconhecido,
    TokensUso,
    custo_externo,
    custo_llm,
    custo_llm_sem_cache,
    tabela_padrao,
)

from ..conftest import EXPERIMENTO_SUBAGENTE


USAGES_EXPERIMENTO = Path(__file__).parent.parent / "fixtures" / "usages_experimento_subagente.json"


def _registros_assistant() -> list[dict]:
    """Registros 'assistant' dos transcripts do experimento, com repetições (D-041).

    Os transcripts completos ficam fora do git (contêm o e-mail do usuário); a fixture guarda
    só id, modelo e usage de cada registro, na mesma ordem.
    """
    return json.loads(USAGES_EXPERIMENTO.read_text())["registros"]


def _usages_dos_transcripts():
    """Uma entrada por resposta da API (deduplicada por message.id), como no verificar.py."""
    vistos: set[str] = set()
    for r in _registros_assistant():
        if r["id"] in vistos:
            continue
        vistos.add(r["id"])
        yield r["model"], r["usage"]


def test_recalculo_experimento_bate_exatamente():
    total = sum((custo_llm(m, u) for m, u in _usages_dos_transcripts()), Decimal(0))
    assert total == Decimal("0.00563035")
    oficial = [json.loads(l) for l in (EXPERIMENTO_SUBAGENTE / "stream.jsonl").read_text().splitlines()]
    oficial_usd = [r for r in oficial if r.get("type") == "result"][-1]["total_cost_usd"]
    assert abs(float(total) - oficial_usd) < 1e-12


def test_sem_deduplicar_conta_a_mais():
    # garantia de que o teste acima depende da deduplicação (armadilha 1 da seção 5.3)
    assert len(_registros_assistant()) > len(list(_usages_dos_transcripts()))


def test_fixture_de_usages_bate_com_os_transcripts_locais():
    # Onde os transcripts completos existem (máquina original), a fixture tem de ser igual a eles.
    arquivos = sorted((EXPERIMENTO_SUBAGENTE / "transcripts").glob("*.jsonl"))
    if not any(a.name == "main.jsonl" for a in arquivos):
        pytest.skip("transcripts completos fora do git (D-041)")
    locais = []
    for arq in arquivos:
        for linha in arq.read_text().splitlines():
            r = json.loads(linha)
            if r.get("type") == "assistant":
                m = r["message"]
                locais.append({"arquivo": arq.name, "id": m["id"], "model": m["model"], "usage": m["usage"]})
    assert locais == _registros_assistant()


def _uso(prompt: int, output: int = 1000) -> dict:
    return {"input_tokens": prompt, "output_tokens": output, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0}


def test_faixa_haiku_99999_tokens_e_barata():
    c = custo_llm("claude-haiku-5-5", _uso(99_999))
    assert c == (Decimal(99_999) * Decimal("0.10") + Decimal(1000) * Decimal("0.50")) / Decimal(1_000_000)


def test_faixa_haiku_100001_tokens_e_cara():
    c = custo_llm("claude-haiku-5-5", _uso(100_001))
    assert c == (Decimal(100_001) * Decimal("0.50") + Decimal(1000) * Decimal("2.50")) / Decimal(1_000_000)


def test_faixa_considera_cache_no_tamanho_do_prompt():
    u = {"input_tokens": 10, "output_tokens": 0, "cache_read_input_tokens": 99_995,
         "cache_creation_input_tokens": 0}
    # 100.005 de prompt: a requisição inteira vai para a faixa cara, mesmo sendo quase tudo cache
    assert custo_llm("claude-haiku-5-5", u) == (10 * Decimal("0.50") + 99_995 * Decimal("0.05")) / Decimal(1_000_000)


def test_inference_geo_us_multiplica_por_1_1():
    base = _uso(1000)
    us = {**base, "inference_geo": "us"}
    assert custo_llm("claude-sonnet-5-5", us) == custo_llm("claude-sonnet-5-5", base) * Decimal("1.1")


def test_cache_1h_e_5m_tem_precos_diferentes():
    u = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
         "cache_creation_input_tokens": 2000,
         "cache_creation": {"ephemeral_5m_input_tokens": 1000, "ephemeral_1h_input_tokens": 1000}}
    assert custo_llm("claude-haiku-5-5", u) == (1000 * Decimal("0.125") + 1000 * Decimal("0.20")) / Decimal(1_000_000)


def test_sem_cache_cobra_tudo_como_entrada():
    u = {"input_tokens": 2, "output_tokens": 100, "cache_read_input_tokens": 0,
         "cache_creation_input_tokens": 8218,
         "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 8218}}
    assert custo_llm_sem_cache("claude-haiku-5-5", u) == (8220 * Decimal("0.10") + 100 * Decimal("0.50")) / Decimal(1_000_000)


def test_modelo_desconhecido_gera_erro():
    with pytest.raises(ModeloDesconhecido):
        custo_llm("gpt-qualquer", _uso(10))


def test_apelidos_e_sufixo_de_data():
    t = tabela_padrao()
    assert t.resolver_modelo("haiku") == "claude-haiku-5-5"
    assert t.resolver_modelo("claude-sonnet-5-5-20261201") == "claude-sonnet-5-5"


def test_custo_jina():
    assert custo_externo("jina_reader", 1_000_000) == Decimal("0.05")
    assert custo_externo("jina_reader", 228_067) == Decimal("0.01140335")


def test_tokens_uso_sem_detalhamento_assume_5m():
    t = TokensUso.de_usage({"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 50})
    assert (t.cache_write_5m, t.cache_write_1h) == (50, 0)


# ---------- contexto ----------

async def test_contexto_subagentes_em_gather_gravam_pai_correto(store):
    async def sub(nome: str):
        async with context.subagent(nome) as ctx:
            await asyncio.sleep(0.01)
            store.registrar_llm(origin="bot_api", ctx=context.current(), model="claude-haiku-5-5",
                                usage=_uso(10, 5), pricing_version="t", cost_usd=0.0,
                                message_id=f"msg_{nome}")
            return ctx

    async with context.trace(user_id="u1", feature="teste") as raiz:
        a, b = await asyncio.gather(sub("pesquisa_a"), sub("pesquisa_b"))
        assert context.current() is raiz

    assert context.current() is None
    linhas = store.chamadas_llm(raiz.trace_id)
    assert {l["agent_name"] for l in linhas} == {"pesquisa_a", "pesquisa_b"}
    for l in linhas:
        assert l["parent_agent_run_id"] == raiz.agent_run_id
        assert l["depth"] == 1
        assert l["trace_id"] == raiz.trace_id
        assert l["user_id"] == "u1"
    assert a.agent_run_id != b.agent_run_id


async def test_subagente_fora_de_trace_falha():
    with pytest.raises(RuntimeError):
        async with context.subagent("x"):
            pass


# ---------- store ----------

def test_store_deduplica_por_message_id(store):
    kw = dict(origin="bot_sdk", ctx=None, model="claude-haiku-5-5", usage=_uso(10), pricing_version="t", cost_usd=0.1)
    assert store.registrar_llm(message_id="m1", **kw) is not None
    assert store.registrar_llm(message_id="m1", **kw) is None
    assert len(store.custos(por="origem")) == 1


def test_store_consumo_jina_conta_ok_e_erro_cobrado(store):
    base = dict(provider="jina_reader", ctx=None, target="u", pricing_version="t", cost_usd=0)
    store.registrar_externo(units=100, status="ok", **base)
    store.registrar_externo(units=20, status="erro_cobrado", **base)
    store.registrar_externo(units=999, status="erro", **base)
    store.registrar_externo(units=5, status="ok", **{**base, "provider": "outro"})
    assert store.jina_consumido_total() == 120


# ---------- guarda de orçamento ----------

def _guarda(store, settings, **kw):
    s = settings.model_copy(update=kw)
    return GuardaOrcamentoJina(store, s)


def test_guarda_recusa_quando_consumido_mais_reserva_passa_do_limite(store, settings):
    g = _guarda(store, settings, jina_limite_total=1_000_000)
    store.registrar_externo(provider="jina_reader", ctx=None, target="x", units=830_001,
                            pricing_version="t", cost_usd=0)
    with pytest.raises(OrcamentoJinaEsgotado, match="limite total"):
        g.verificar()


def test_guarda_aceita_no_limite_exato(store, settings):
    g = _guarda(store, settings, jina_limite_total=1_000_000)
    store.registrar_externo(provider="jina_reader", ctx=None, target="x", units=830_000,
                            pricing_version="t", cost_usd=0)
    g.verificar()  # 830.000 + 170.000 == 1.000.000: ainda cabe


def test_guarda_limite_por_execucao(store, settings):
    g = _guarda(store, settings)
    g.verificar()
    g.registrar_consumo(30_001)  # 30.001 + 170.000 > 200.000
    with pytest.raises(OrcamentoJinaEsgotado, match="por execução"):
        g.verificar()


def test_guarda_conta_reservas_em_andamento(store, settings):
    g = _guarda(store, settings, jina_max_tokens_por_execucao=400_000)
    with g.reservar():
        with g.reservar():  # 2 x 170.000 = 340.000 cabe em 400.000
            with pytest.raises(OrcamentoJinaEsgotado):
                with g.reservar():  # 510.000 não cabe
                    pass
    g.verificar()  # reservas liberadas


def test_impossivel_ultrapassar_limite_total_em_sequencia(store, settings):
    """Simula chamadas que gastam sempre o máximo: o total nunca passa do limite."""
    g = _guarda(store, settings, jina_limite_total=1_000_000, jina_max_tokens_por_execucao=10**9)
    chamadas = 0
    while True:
        try:
            with g.reservar():
                store.registrar_externo(provider="jina_reader", ctx=None, target="x", units=170_000,
                                        pricing_version="t", cost_usd=0)
                g.registrar_consumo(170_000)
                chamadas += 1
        except OrcamentoJinaEsgotado:
            break
    assert chamadas == 5
    assert store.jina_consumido_total() <= 1_000_000


def test_cli_orcamento(store, capsys):
    from app.__main__ import main

    store.registrar_externo(provider="jina_reader", ctx=None, target="seed", units=228_067,
                            pricing_version="t", cost_usd=0)
    assert main(["orcamento"]) == 0
    out = capsys.readouterr().out
    assert "228.067" in out
    assert "9.771.933" in out
