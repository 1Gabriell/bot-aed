"""Fase 4: pipeline de ponta a ponta com Jina por fixture (respx/cache) e IA falsa."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.nucleo.ia.backends import ErroIA
from app.web import fluxo as pipeline
from app.web.extracao.jina import BASE_URL
from app.web.extracao.url import UrlInvalida

from ..conftest import FIXTURES_JINA
from ..fakes import BackendFalso, relatorio_valido

ARQUIVOS = ["conteudo_extraido.md", "metadados.json", "relatorio.json", "relatorio.md"]


def fixture(slug: str) -> dict:
    return json.loads((FIXTURES_JINA / f"{slug}.json").read_text())


def resposta_jina(corpo: dict) -> httpx.Response:
    return httpx.Response(200, json=corpo, headers={"x-usage-tokens": str(corpo["data"]["usage"]["tokens"])})


@pytest.fixture
def semeado(settings, store):
    from scripts.seed import semear

    semear()
    return store


def _indice(settings) -> list[dict]:
    with (settings.dir_saidas / "indice.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


async def test_ponta_a_ponta_com_jina_por_fixture(settings, store):
    ia = BackendFalso([relatorio_valido()], store)
    with respx.mock() as m:
        m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(fixture("example_com")))
        r = await pipeline.analisar_url("https://example.com", backend=ia)
    assert r.status == "ok"
    pasta = Path(r.pasta)
    assert sorted(p.name for p in pasta.iterdir()) == ARQUIVOS
    assert pasta.parent.parent == settings.dir_saidas
    assert pasta.name.endswith("_example_com")

    meta = json.loads((pasta / "metadados.json").read_text())
    for campo in ("url", "url_final", "titulo", "coletado_em", "gerado_em", "sha256_conteudo", "status",
                  "extracao", "ia", "trechos_nao_verificados", "custo_total_usd", "trace_id"):
        assert campo in meta, campo
    assert meta["extracao"]["tokens_jina"] == 341 and meta["extracao"]["do_cache"] is False
    assert meta["ia"]["versao_prompt"] == "subagente_juridico_v1"
    assert meta["ia"]["modelo"] == "claude-haiku-5-5"
    conteudo = (pasta / "conteudo_extraido.md").read_text()
    assert conteudo == fixture("example_com")["data"]["content"]
    import hashlib
    assert meta["sha256_conteudo"] == hashlib.sha256(conteudo.encode()).hexdigest()

    # custos no mesmo trace_id, com os agentes certos
    ext = store.chamadas_externas(r.trace_id)
    llm = store.chamadas_llm(r.trace_id)
    assert len(ext) == 1 and ext[0]["agent_name"] == "extrator_jina"
    assert len(llm) == 1 and llm[0]["agent_name"] == "subagente_juridico"
    assert llm[0]["depth"] == 1 and llm[0]["parent_agent_run_id"] is not None
    assert ext[0]["agent_run_id"] != llm[0]["agent_run_id"]
    assert meta["custo_total_usd"] == pytest.approx(ext[0]["cost_usd"] + llm[0]["cost_usd"])

    linhas = _indice(settings)
    assert len(linhas) == 1
    l = linhas[0]
    assert l["url"] == "https://example.com/" and l["status"] == "ok" and l["relevancia_juridica"] == "nenhuma"
    assert l["tokens_jina"] == "341" and l["jina_do_cache"] == "False"
    assert l["pasta"] == str(pasta.relative_to(settings.dir_saidas))

    md = (pasta / "relatorio.md").read_text()
    assert md.startswith("# Example Domain\n")
    assert "**Status:** completo" in md and "**Relevância jurídica:** Nenhuma" in md
    assert "(horário de Brasília)" in md
    assert "Nome/razão social: não encontrado na página" in md
    assert "Não é parecer\njurídico" not in md and "Não é parecer jurídico" in md
    assert "Custo desta análise: US$" in md

    rj = json.loads((pasta / "relatorio.json").read_text())
    assert rj["status"] == "ok" and rj["relatorio"]["informacoes_uteis"][0]["trecho_verificado"] is True


async def test_do_cache_semeado_nao_chama_jina(semeado, settings):
    ia = BackendFalso([relatorio_valido()], semeado)
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        r = await pipeline.analisar_url("https://example.com", backend=ia)
        assert not rota.called
    assert r.status == "ok"
    assert r.metadados["extracao"]["do_cache"] is True
    assert r.metadados["custo_jina_usd"] == 0
    assert semeado.jina_consumido_total() == 228_067


async def test_falha_de_extracao_nao_chama_ia(semeado, settings):
    ia = BackendFalso([], semeado)
    ml = fixture("mercadolivre_com_br")
    with respx.mock() as m:
        rota = m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(ml))
        r = await pipeline.analisar_url("https://www.mercadolivre.com.br", backend=ia)
    assert rota.call_count == 1  # 1ª do cache (semente), 2ª (shadow DOM) nova
    assert ia.chamadas == []
    assert r.status == "falha_extracao"
    pasta = Path(r.pasta)
    assert sorted(p.name for p in pasta.iterdir()) == ARQUIVOS
    md = (pasta / "relatorio.md").read_text()
    assert "Não foi possível extrair" in md and "enviar um print" in md
    assert "shadow DOM" in md
    assert "IA não chamada" in md
    assert r.metadados["ia"]["chamada"] is False
    assert json.loads((pasta / "relatorio.json").read_text())["falha"]["tipo"] == "falha_extracao"
    assert semeado.chamadas_llm(r.trace_id) == []
    assert semeado.jina_consumido_total() == 228_067 + 72


async def test_wikipedia_parcial_com_porcentagem(semeado, settings):
    ia = BackendFalso([relatorio_valido(titulo="Brasil", informacoes_uteis=[])], semeado)
    r = await pipeline.analisar_url("https://pt.wikipedia.org/wiki/Brasil", backend=ia)
    assert r.status == "parcial"
    pct = r.metadados["ia"]["pct_analisado"]
    assert 27 <= pct <= 29  # 95 mil tokens x 1,5 caracteres = 142.500 de 493.580 (D-038)
    md = Path(r.pasta, "relatorio.md").read_text()
    assert f"**Status:** parcial ({str(pct).replace('.', ',')}% analisado)" in md
    assert "só os primeiros" in md
    assert _indice(settings)[0]["status"] == "parcial"
    # o conteúdo extraído guardado é o completo (evidência), não o cortado
    assert len(Path(r.pasta, "conteudo_extraido.md").read_text()) == 493_580


async def test_erro_formato_salva_resposta_bruta(semeado, settings):
    ia = BackendFalso(["não sei", "também não"], semeado)
    r = await pipeline.analisar_url("https://example.com", backend=ia)
    assert r.status == "erro_formato"
    pasta = Path(r.pasta)
    assert (pasta / "resposta_bruta_ia.txt").read_text().startswith("não sei")
    assert "formato" in (pasta / "relatorio.md").read_text()
    assert len(semeado.chamadas_llm(r.trace_id)) == 2


async def test_erro_ia_nao_quebra(semeado, settings):
    class Quebrado:
        nome = "quebrado"

        async def gerar(self, *a):
            raise ErroIA("claude CLI indisponível")

    r = await pipeline.analisar_url("https://example.com", backend=Quebrado())
    assert r.status == "erro_ia"
    assert "claude CLI indisponível" in Path(r.pasta, "relatorio.md").read_text()


async def test_url_invalida_nao_cria_pasta(settings):
    with pytest.raises(UrlInvalida):
        await pipeline.analisar_url("http://localhost:8000/", backend=BackendFalso([]))
    assert not settings.dir_saidas.exists()


async def test_trecho_nao_verificado_aparece_no_relatorio(semeado, settings):
    rel = relatorio_valido(informacoes_uteis=[{"categoria": "contato", "descricao": "Telefone", "trecho": "(71) 9999-0000"}])
    r = await pipeline.analisar_url("https://example.com", backend=BackendFalso([rel], semeado))
    md = Path(r.pasta, "relatorio.md").read_text()
    assert "(trecho não localizado na página)" in md
    assert r.metadados["trechos_nao_verificados"] == 1


async def test_duas_analises_mesma_url_pastas_diferentes(semeado, settings):
    ia = BackendFalso([relatorio_valido(), relatorio_valido()], semeado)
    r1 = await pipeline.analisar_url("https://example.com", backend=ia)
    r2 = await pipeline.analisar_url("https://example.com", backend=ia)
    assert r1.pasta != r2.pasta
    assert len(_indice(settings)) == 2


def test_custos_por_url(semeado, settings):
    import asyncio

    ia = BackendFalso([relatorio_valido()], semeado)
    asyncio.run(pipeline.analisar_url("https://example.com", backend=ia))
    linhas = semeado.custos(por="url")
    ia_linha = [l for l in linhas if l["tipo"] == "ia"]
    assert ia_linha[0]["chave"] == "https://example.com/"


# ---------- CLI ----------

def test_cli_analisar_do_cache(semeado, settings, monkeypatch, capsys):
    from app.__main__ import main

    monkeypatch.setattr(pipeline, "criar_backend", lambda *a, **k: BackendFalso([relatorio_valido()], semeado))
    assert main(["analisar", "https://example.com"]) == 0
    out = capsys.readouterr().out
    assert "[ok]" in out and "Jina 341 tokens (cache)" in out
    assert "consumido total: 228.067" in out


def test_cli_analisar_url_invalida(settings, capsys):
    from app.__main__ import main

    assert main(["analisar", "http://127.0.0.1/"]) == 2
    assert "URL recusada" in capsys.readouterr().out


def test_cli_lote_para_quando_orcamento_acaba(semeado, settings, monkeypatch, tmp_path, capsys):
    from app.__main__ import main

    monkeypatch.setattr(pipeline, "criar_backend", lambda *a, **k: BackendFalso(lambda *x: json.dumps(relatorio_valido()), semeado))
    # deixa só 100 mil tokens até o limite: qualquer chamada nova (reserva 170 mil) é recusada
    semeado.registrar_externo(provider="jina_reader", ctx=None, target="x", units=9_500_000 - 228_067 - 100_000,
                              pricing_version="t", cost_usd=0)
    lista = tmp_path / "urls.txt"
    lista.write_text("# comentário\nhttps://example.com\nhttps://nao-esta-no-cache.com.br/\nhttps://books.toscrape.com\n")
    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=BASE_URL)
        assert main(["lote", str(lista)]) == 0
        assert not rota.called
    out = capsys.readouterr().out
    assert "Lote interrompido" in out
    assert "(3/3)" not in out
    linhas = _indice(settings)
    assert [l["status"] for l in linhas] == ["ok", "falha_extracao"]


def test_cli_lote_url_invalida_nao_para(semeado, settings, monkeypatch, tmp_path, capsys):
    from app.__main__ import main

    monkeypatch.setattr(pipeline, "criar_backend", lambda *a, **k: BackendFalso(lambda *x: json.dumps(relatorio_valido()), semeado))
    lista = tmp_path / "urls.txt"
    lista.write_text("ftp://x.com/\nhttps://example.com\n")
    assert main(["lote", str(lista)]) == 0
    out = capsys.readouterr().out
    assert "URL recusada" in out and "1 com relatório, 1 com falha" in out


def test_cli_custos(semeado, settings, monkeypatch, capsys):
    from app.__main__ import main

    monkeypatch.setattr(pipeline, "criar_backend", lambda *a, **k: BackendFalso([relatorio_valido()], semeado))
    main(["analisar", "https://example.com"])
    capsys.readouterr()
    for por in ("dia", "url", "modelo", "origem"):
        assert main(["custos", "--por", por]) == 0
        assert "Total" in capsys.readouterr().out


# ---------- API ----------

@pytest.fixture
def cliente_api(semeado, monkeypatch):
    from app.api import app

    monkeypatch.setattr(pipeline, "criar_backend", lambda *a, **k: BackendFalso(lambda *x: json.dumps(relatorio_valido()), semeado))
    return TestClient(app)


def test_api_health_e_orcamento(cliente_api):
    assert cliente_api.get("/health").json() == {"status": "ok"}
    o = cliente_api.get("/orcamento").json()
    assert o["consumido_total"] == 228_067 and o["restante_cota"] == 9_771_933


def test_api_analisar(cliente_api, settings):
    r = cliente_api.post("/analisar", json={"url": "https://example.com", "modelo": "haiku"})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok" and d["relatorio"]["relevancia_juridica"] == "nenhuma"
    assert Path(d["pasta"]).is_dir()
    assert d["custos"]["jina_do_cache"] is True and d["custos"]["tokens_jina"] == 341
    c = cliente_api.get("/admin/custos", params={"por": "url"}).json()
    assert any(l["chave"] == "https://example.com/" for l in c["linhas"])


def test_api_url_invalida_422(cliente_api):
    r = cliente_api.post("/analisar", json={"url": "http://192.168.0.1/"})
    assert r.status_code == 422 and "URL recusada" in r.json()["detail"]


def test_api_recusa_cliente_remoto(semeado):
    from app.api import app

    c = TestClient(app, client=("203.0.113.9", 5555))
    assert c.get("/health").status_code == 403


async def test_pagina_no_limite_do_jina_e_sinalizada(settings, store, monkeypatch):
    from app.nucleo import config

    s = settings.model_copy(update={"jina_max_tokens_por_pagina": 2681})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    ia = BackendFalso([relatorio_valido(informacoes_uteis=[])], store)
    with respx.mock() as m:
        m.get(url__startswith=BASE_URL).mock(return_value=resposta_jina(fixture("books_toscrape_com")))
        r = await pipeline.analisar_url("https://books.toscrape.com", backend=ia)
    assert r.metadados["extracao"]["cortado_no_limite_jina"] == 2681
    assert "provavelmente foi cortada" in Path(r.pasta, "relatorio.md").read_text()


async def test_pagina_abaixo_do_limite_nao_e_sinalizada(semeado, settings):
    r = await pipeline.analisar_url("https://example.com", backend=BackendFalso([relatorio_valido()], semeado))
    assert r.metadados["extracao"]["cortado_no_limite_jina"] is None
