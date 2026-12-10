"""Fase 2: extração com Jina simulado (respx) e fixtures reais. Nenhuma chamada de rede."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from app.nucleo.usage import context
from app.web.dependencias import cache_jina, cliente_jina
from app.web.extracao.cache import VARIANTE_PADRAO, VARIANTE_SHADOW, EntradaCache, chave_cache
from app.web.extracao.extrator import extrair_pagina
from app.web.extracao.jina import BASE_URL, ErroJina
from app.web.extracao.qualidade import avaliar
from app.web.extracao.url import UrlInvalida, normalizar_url, slug_url, validar_url
from app.web.orcamento import OrcamentoJinaEsgotado

from ..conftest import FIXTURES_JINA


def fixture(slug: str) -> dict:
    return json.loads((FIXTURES_JINA / f"{slug}.json").read_text())


def resposta_jina(corpo: dict, status: int = 200) -> httpx.Response:
    tokens = (corpo.get("data") or {}).get("usage", {}).get("tokens", 0)
    return httpx.Response(status, json=corpo, headers={"x-usage-tokens": str(tokens)})


# ---------- URL ----------

@pytest.mark.parametrize("url", [
    "ftp://example.com/x", "javascript:alert(1)", "http://localhost:8000/", "http://127.0.0.1/",
    "http://10.0.0.5/admin", "http://192.168.1.1", "http://[::1]/", "http://169.254.169.254/latest",
    "http://2130706433/", "http://0x7f000001/", "http://intranet/", "http://app.local/",
    "https://user:senha@example.com/", "", "   ", "https://example.com/" + "a" * 2100,
    "https://exa mple.com/", "http://0.0.0.0/",
])
def test_url_invalida_recusada(url):
    with pytest.raises(UrlInvalida):
        validar_url(url)


def test_url_valida_normalizada():
    assert validar_url("HTTPS://WWW.Gov.br:443/pt-br#topo") == "https://www.gov.br/pt-br"
    assert validar_url("https://example.com") == "https://example.com/"
    assert validar_url("http://8.8.8.8/x?a=1") == "http://8.8.8.8/x?a=1"
    assert normalizar_url("https://example.com/") == normalizar_url("https://example.com")


def test_slug_igual_ao_dos_experimentos():
    assert slug_url("https://www.gov.br/pt-br") == "gov_br_pt_br"
    assert slug_url("https://webscraper.io/test-sites/e-commerce/allinone") == "webscraper_io_test_sites_e_commerce_allinone"


async def test_url_invalida_nao_chama_jina(settings):
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        with pytest.raises(UrlInvalida):
            await cliente_jina().ler("http://localhost/")
        assert not rota.called


# ---------- chamada ao Jina ----------

async def test_cabecalhos_enviados_e_consumo_gravado(settings, store):
    corpo = fixture("example_com")
    with respx.mock() as m:
        rota = m.get(BASE_URL + "https://example.com/").mock(return_value=resposta_jina(corpo))
        async with context.trace(feature="teste"):
            async with context.subagent("extrator_jina") as ctx:
                p = await cliente_jina().ler("https://example.com")
    req = rota.calls.last.request
    assert req.headers["X-Max-Tokens"] == "170000"
    assert req.headers["X-Retain-Images"] == "none"
    assert req.headers["X-Timeout"] == "60"
    assert req.headers["Accept"] == "application/json"
    assert req.headers["Authorization"] == "Bearer jina_teste_falsa"
    assert "X-With-Shadow-Dom" not in req.headers
    assert "X-Remove-Selector" not in req.headers  # rodapé mantido (D-005)
    assert p.tokens == 341 and not p.do_cache and p.titulo == "Example Domain"
    linhas = store.chamadas_externas()
    assert len(linhas) == 1
    l = linhas[0]
    assert (l["provider"], l["units"], l["status"], l["http_status"]) == ("jina_reader", 341, "ok", 200)
    assert l["trace_id"] == ctx.trace_id and l["agent_name"] == "extrator_jina"
    assert l["cost_usd"] == pytest.approx(341 * 0.05 / 1e6)
    assert "jina_teste_falsa" not in json.dumps(linhas)  # a chave nunca é gravada


async def test_x_usage_tokens_tem_prioridade(settings, store):
    corpo = fixture("example_com")
    with respx.mock() as m:
        m.get(url__startswith=BASE_URL).mock(
            return_value=httpx.Response(200, json=corpo, headers={"x-usage-tokens": "999"}))
        p = await cliente_jina().ler("https://example.com")
    assert p.tokens == 999
    assert store.jina_consumido_total() == 999


async def test_cache_evita_segunda_chamada(settings, store):
    corpo = fixture("books_toscrape_com")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(corpo))
        c = cliente_jina()
        p1 = await c.ler("https://books.toscrape.com")
        p2 = await c.ler("https://books.toscrape.com/")
    assert rota.call_count == 1
    assert not p1.do_cache and p2.do_cache
    assert p2.conteudo == p1.conteudo
    assert store.jina_consumido_total() == 2681
    arq = settings.dir_cache_jina / f"{chave_cache('https://books.toscrape.com/')}.json"
    salvo = json.loads(arq.read_text())
    assert salvo["opcoes"]["X-Max-Tokens"] == "170000" and "Authorization" not in salvo["opcoes"]


async def test_sem_cache_forca_nova_chamada(settings, store):
    corpo = fixture("example_com")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(corpo))
        c = cliente_jina()
        await c.ler("https://example.com")
        await c.ler("https://example.com", usar_cache=False)
    assert rota.call_count == 2


async def test_cache_expirado_e_ignorado(settings):
    cache = cache_jina()
    velho = (datetime.now(UTC) - timedelta(days=31)).isoformat()
    e = EntradaCache(url="https://example.com", url_normalizada="https://example.com/", variante=VARIANTE_PADRAO,
                     coletado_em=velho, opcoes={}, origem="jina", resposta=fixture("example_com"))
    cache.gravar(e)
    assert cache.ler("https://example.com/") is None
    cache.gravar(e.model_copy(update={"fixo": True}))
    assert cache.ler("https://example.com/") is not None


async def test_shadow_dom_tem_chave_de_cache_diferente():
    assert chave_cache("https://x.com.br/", VARIANTE_PADRAO) != chave_cache("https://x.com.br/", VARIANTE_SHADOW)


async def test_guarda_bloqueia_antes_do_http(settings, store):
    store.registrar_externo(provider="jina_reader", ctx=None, target="seed", units=9_400_000,
                            pricing_version="t", cost_usd=0)
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        with pytest.raises(OrcamentoJinaEsgotado):
            await cliente_jina().ler("https://example.com")
        assert not rota.called
    assert store.jina_consumido_total() == 9_400_000


async def test_cache_funciona_mesmo_com_orcamento_esgotado(settings, store):
    corpo = fixture("example_com")
    with respx.mock() as m:
        m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(corpo))
        await cliente_jina().ler("https://example.com")
    store.registrar_externo(provider="jina_reader", ctx=None, target="x", units=9_500_000,
                            pricing_version="t", cost_usd=0)
    p = await cliente_jina().ler("https://example.com")
    assert p.do_cache


async def test_retry_em_5xx_uma_vez_e_grava_erro_cobrado(settings, store):
    corpo = fixture("example_com")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(side_effect=[
            httpx.Response(503, json={"code": 503, "message": "busy"}, headers={"x-usage-tokens": "10"}),
            resposta_jina(corpo),
        ])
        p = await cliente_jina().ler("https://example.com")
    assert rota.call_count == 2
    assert p.chamadas_http == 2 and p.tokens_cobrados_agora == 351
    st = [l["status"] for l in store.chamadas_externas()]
    assert st == ["erro_cobrado", "ok"]
    assert store.jina_consumido_total() == 351


async def test_retry_no_maximo_uma_vez(settings, store):
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=httpx.Response(429, json={"code": 429}))
        with pytest.raises(ErroJina) as ei:
            await cliente_jina().ler("https://example.com")
    assert rota.call_count == 2
    assert ei.value.http_status == 429
    assert [l["status"] for l in store.chamadas_externas()] == ["erro", "erro"]


async def test_erro_4xx_nao_repete(settings, store):
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=httpx.Response(422, json={"code": 422, "readableMessage": "x"}))
        with pytest.raises(ErroJina):
            await cliente_jina().ler("https://example.com")
    assert rota.call_count == 1


async def test_timeout_registrado_sem_repetir(settings, store):
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(side_effect=httpx.ReadTimeout("lento"))
        with pytest.raises(ErroJina, match="timeout"):
            await cliente_jina().ler("https://example.com")
    assert rota.call_count == 1
    assert store.chamadas_externas()[0]["status"] == "erro"


async def test_sem_chave_nao_chama(settings, monkeypatch):
    from app.nucleo import config

    s = settings.model_copy(update={"jina_api_key": None})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        with pytest.raises(ErroJina, match="JINA_API_KEY"):
            await cliente_jina().ler("https://example.com")
        assert not rota.called


# ---------- qualidade ----------

ESPERADO_OK = [
    "example_com", "books_toscrape_com", "quotes_toscrape_com", "scrapethissite_com_pages_simple",
    "quotes_toscrape_com_js", "webscraper_io_test_sites_e_commerce_allinone",
    "webscraper_io_test_sites_e_commerce_ajax", "pt_wikipedia_org_wiki_brasil", "gov_br_pt_br",
    "ibge_gov_br", "python_org_about", "amazon_com_br",
]


@pytest.mark.parametrize("slug", ESPERADO_OK)
def test_qualidade_ok_nas_fixtures_boas(slug):
    d = fixture(slug)["data"]
    av = avaliar(d["content"], d["usage"]["tokens"], d.get("warning"))
    assert av.ok, av.motivo
    assert not av.pede_shadow_dom


def test_qualidade_mercado_livre_insuficiente():
    d = fixture("mercadolivre_com_br")["data"]
    av = avaliar(d["content"], d["usage"]["tokens"], d.get("warning"))
    assert av.status == "insuficiente"
    assert av.pede_shadow_dom


def test_qualidade_dominada_por_cookies_mesmo_longa():
    texto = ("Usamos cookies para melhorar sua experiência. " * 30) + "\n\nOlá."
    av = avaliar(texto, 500)
    assert av.status == "insuficiente" and "avisos" in av.motivo


def test_qualidade_texto_curto_com_muitos_links():
    texto = "\n".join(f"[a](https://x.com/{i})" for i in range(100))
    assert avaliar(texto, 3000).status == "insuficiente"


async def test_mercado_livre_tenta_de_novo_com_shadow_dom_e_falha(settings, store):
    ml = fixture("mercadolivre_com_br")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(ml))
        r = await extrair_pagina(cliente_jina(), "https://www.mercadolivre.com.br")
    assert rota.call_count == 2
    primeira, segunda = (c.request for c in rota.calls)
    assert "X-With-Shadow-Dom" not in primeira.headers
    assert segunda.headers["X-With-Shadow-Dom"] == "true"
    assert segunda.headers["X-Engine"] == "browser"
    assert segunda.headers["X-Max-Tokens"] == "170000"
    assert r.status == "falha"
    assert [t.variante for t in r.tentativas] == [VARIANTE_PADRAO, VARIANTE_SHADOW]
    assert "shadow DOM" in r.motivo_falha
    assert store.jina_consumido_total() == 144


async def test_mercado_livre_com_shadow_dom_bem_sucedido(settings, store):
    ml = fixture("mercadolivre_com_br")
    bom = fixture("books_toscrape_com")
    with respx.mock() as m:
        m.get(url__startswith=BASE_URL).mock(side_effect=[resposta_jina(ml), resposta_jina(bom)])
        r = await extrair_pagina(cliente_jina(), "https://www.mercadolivre.com.br")
    assert r.status == "ok"
    assert r.pagina.variante == VARIANTE_SHADOW
    assert r.tokens_cobrados_agora == 72 + 2681


async def test_retry_shadow_bloqueado_pela_guarda_vira_falha(settings, store):
    ml = fixture("mercadolivre_com_br")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(ml))
        c = cliente_jina()
        c.guarda.registrar_consumo(30_000)  # 30.000 + 170.000 cabe; 30.072 + 170.000 não
        r = await extrair_pagina(c, "https://www.mercadolivre.com.br")
    assert rota.call_count == 1
    assert r.status == "falha" and "execução" in r.motivo_falha


async def test_extracao_ok_nao_tenta_de_novo(settings):
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(fixture("gov_br_pt_br")))
        r = await extrair_pagina(cliente_jina(), "https://www.gov.br/pt-br")
    assert r.status == "ok" and rota.call_count == 1 and len(r.tentativas) == 1


# ---------- semente ----------

def test_seed_idempotente_e_cache_dos_13_sites(settings, store):
    from scripts.seed import semear

    r1 = semear()
    r2 = semear()
    assert r1 == {"importadas": 13, "ja_existiam": 0, "semente_gravada": 1, "total_paginas": 13}
    assert r2 == {"importadas": 0, "ja_existiam": 13, "semente_gravada": 0, "total_paginas": 13}
    assert store.jina_consumido_total() == 228_067


async def test_seed_serve_do_cache_sem_rede(settings, store):
    from scripts.seed import semear

    semear()
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        p = await cliente_jina().ler("https://pt.wikipedia.org/wiki/Brasil")
        r = await extrair_pagina(cliente_jina(), "https://www.amazon.com.br")
        assert not rota.called
    assert p.do_cache and p.origem_cache == "seed" and p.tokens == 163_440
    assert r.status == "ok" and r.pagina.do_cache
