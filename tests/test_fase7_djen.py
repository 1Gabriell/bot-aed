"""Fase 7: fonte DJEN sem IA (número CNJ, consultas, cliente, normalização, fluxo e CLI).

Sem rede: o DJEN é simulado com `respx` a partir das fixtures sintéticas de
`tests/fixtures/djen/`; o tempo é um relógio falso (nenhuma espera real).
"""
from __future__ import annotations

import copy
import json
import re
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from app import config
from app.config import RAIZ
from app.fontes import processo_cnj
from app.fontes.djen import cliente as cliente_mod
from app.fontes.djen import consulta as consulta_mod
from app.fontes.djen.cache import CacheDJEN
from app.fontes.djen.cliente import ClienteDJEN, ErroDJEN, LimiteDJEN, Ritmo
from app.fontes.djen.consulta import (
    ConsultaInvalida,
    consulta_livre,
    consulta_oab,
    consulta_parte,
    consulta_processo,
    criar,
)
from app.fontes.djen.normalizar import agrupar_por_processo, limpar_texto, normalizar_itens
from app.fontes.processo_cnj import ProcessoInvalido
from app.usage.pricing import custo_externo, tabela_padrao

FIX = RAIZ / "tests" / "fixtures" / "djen"
AMOSTRAS = RAIZ / "data" / "amostras" / "djen"
HOJE = date(2026, 12, 10)
NUM = "1234567-33.2026.8.05.0001"


def fixture(nome: str):
    return json.loads((FIX / f"{nome}.example.json").read_text(encoding="utf-8"))


class RelogioFalso:
    def __init__(self) -> None:
        self.t = 1000.0
        self.esperas: list[float] = []

    def agora(self) -> float:
        return self.t

    async def dormir(self, s: float) -> None:
        self.esperas.append(round(s, 3))
        self.t += s


@pytest.fixture
def djen(settings, monkeypatch):
    """Settings com o ritmo padrão (3,2 s), hoje fixo em 10/12/2026 e ritmo do processo zerado."""
    monkeypatch.setattr(consulta_mod, "hoje_brasilia", lambda: HOJE)
    monkeypatch.setattr(cliente_mod, "_ritmo_processo", None)
    return settings


def novo_cliente(settings, store, relogio=None, **ajustes) -> tuple[ClienteDJEN, RelogioFalso]:
    s = settings.model_copy(update=ajustes) if ajustes else settings
    r = relogio or RelogioFalso()
    c = ClienteDJEN(s, store, tabela_padrao(), CacheDJEN(s.dir_cache_djen), relogio=r,
                    ritmo=Ritmo(s.djen_intervalo_min_s))
    return c, r


def resp(corpo, status=200, restante="19", limite="20") -> httpx.Response:
    return httpx.Response(status, json=corpo, headers={"x-ratelimit-remaining": restante, "x-ratelimit-limit": limite})


def paginas_sinteticas(total: int, por_pagina: int = 100) -> list[dict]:
    """`total` itens a partir da fixture do processo (ids novos), em páginas de 100."""
    base = fixture("comunicacoes_processo")["items"][1]
    itens = []
    for i in range(total):
        it = copy.deepcopy(base)
        it["id"] = 800000 + i
        it["hash"] = f"Sintetico{i}"
        itens.append(it)
    return [{"status": "success", "count": total, "items": itens[k:k + por_pagina]}
            for k in range(0, total, por_pagina)]


# ---------- número CNJ ----------

@pytest.mark.parametrize("numero", [NUM, "7654321-76.2025.8.05.0080", "1111111-65.2026.5.05.0011"])
def test_numeros_das_fixtures_sao_validos(numero):
    assert processo_cnj.valido(numero)
    d = processo_cnj.limpar(numero)
    assert processo_cnj.formatar(d) == numero
    for pos in range(20):  # trocar qualquer dígito invalida
        trocado = d[:pos] + str((int(d[pos]) + 1) % 10) + d[pos + 1:]
        assert not processo_cnj.valido(trocado), pos


def test_numeros_reais_das_amostras_sao_validos():
    arquivos = sorted(AMOSTRAS.glob("*/djen_amostra*.json"))
    if not arquivos:
        pytest.skip("sem amostras reais em data/amostras/djen/ (fora do git)")
    numeros = {it["numero_processo"] for f in arquivos for it in json.loads(f.read_text())["items"]}
    assert numeros and all(processo_cnj.valido(n) for n in numeros)


def test_gerar_dv_e_erros():
    assert processo_cnj.gerar_dv("1234567", "2026", "8", "05", "0001") == "33"
    with pytest.raises(ProcessoInvalido, match="20 dígitos"):
        processo_cnj.limpar("123-45")
    assert not processo_cnj.valido("abc")


def _numero(j: str, tr: str) -> str:
    dv = processo_cnj.gerar_dv("0000001", "2026", j, tr, "0001")
    return f"0000001{dv}2026{j}{tr}0001"


@pytest.mark.parametrize("j,tr,sigla", [
    ("8", "05", "TJBA"), ("8", "07", "TJDFT"), ("8", "26", "TJSP"), ("8", "99", None),
    ("5", "05", "TRT5"), ("5", "15", "TRT15"), ("5", "00", "TST"),
    ("4", "01", "TRF1"), ("4", "06", "TRF6"), ("6", "05", "TRE-BA"), ("6", "00", "TSE"),
    ("3", "00", "STJ"), ("1", "00", "STF"), ("7", "00", "STM"), ("9", "26", "TJMSP"), ("2", "00", None),
])
def test_tribunal_pelo_numero(j, tr, sigla):
    n = _numero(j, tr)
    assert processo_cnj.valido(n)
    assert processo_cnj.tribunal(n) == sigla


def test_siglas_conferem_com_a_lista_de_tribunais():
    siglas = {i["sigla"] for g in fixture("tribunais") for i in g["instituicoes"]}
    for j, tr in (("8", "05"), ("5", "05"), ("4", "01"), ("6", "05"), ("3", "00"), ("5", "00"), ("7", "00")):
        assert processo_cnj.tribunal(_numero(j, tr)) in siglas


# ---------- consultas (seção 5.2) ----------

def test_consulta_processo_com_e_sem_mascara(djen):
    a = consulta_processo(NUM)
    b = consulta_processo("12345673320268050001")
    assert a.parametros() == b.parametros() == {"numeroProcesso": "12345673320268050001", "itensPorPagina": "100"}
    c = consulta_processo(NUM, desde="2026-12-01", meio="e")
    assert c.parametros()["dataDisponibilizacaoInicio"] == "2026-12-01" and c.parametros()["meio"] == "E"


def test_consulta_oab_padrao_7_dias(djen):
    c = consulta_oab(" 99.999 ", "ba", sigla_tribunal="TRT5")
    p = c.parametros()
    assert p == {"numeroOab": "99999", "ufOab": "BA", "siglaTribunal": "TRT5", "dataDisponibilizacaoInicio": "2026-12-03",
                 "dataDisponibilizacaoFim": "2026-12-10", "itensPorPagina": "100"}


def test_consulta_parte_valida(djen):
    c = consulta_parte("  Maria   Exemplo  ", "TJBA", "2026-11-01", "2026-11-30", meio="E")
    assert c.parametros()["nomeParte"] == "Maria Exemplo" and c.parametros()["meio"] == "E"


def test_consulta_livre_valida(djen):
    c = consulta_livre({"siglaTribunal": "TJBA", "texto": "penhora", "dataDisponibilizacaoInicio": "2026-12-09"})
    assert c.parametros()["texto"] == "penhora" and c.parametros()["itensPorPagina"] == "100"


@pytest.mark.parametrize("fabrica,trecho", [
    (lambda: consulta_processo("1234567-34.2026.8.05.0001"), "dígito verificador"),
    (lambda: consulta_processo("123"), "20 dígitos"),
    (lambda: consulta_processo(NUM, desde="2026-12-11"), "futuro"),
    (lambda: consulta_processo(NUM, desde="2026-12-05", ate="2026-12-01"), "depois de"),
    (lambda: consulta_processo(NUM, desde="05/12/2026"), "data inválida"),
    (lambda: criar(tipo="processo", numero_processo=NUM, numero_oab="1"), "não aceito"),
    (lambda: consulta_oab("99999", "XX"), "UF inválida"),
    (lambda: consulta_oab("99A99", "BA"), "só dígitos"),
    (lambda: consulta_oab("99999", ""), "juntos"),
    (lambda: consulta_oab("99999", "BA", desde="2026-10-01", ate="2026-12-01"), "máximo de 30"),
    (lambda: consulta_parte("Maria", "TJBA", "2026-11-01", "2026-11-30"), "2 palavras"),
    (lambda: consulta_parte("Maria Exemplo", "", "2026-11-01", "2026-11-30"), "tribunal"),
    (lambda: consulta_parte("Maria Exemplo", "TJBA", None, "2026-11-30"), "'desde' e 'ate'"),
    (lambda: consulta_parte("Maria Exemplo", "TJBA", "2026-09-01", "2026-11-30"), "máximo de 30"),
    (lambda: consulta_livre({"meio": "E"}), "pelo menos um"),
    (lambda: consulta_livre({"siglaTribunal": "TJBA", "pagina": "2"}), "desconhecido"),
    (lambda: consulta_livre({"numeroOab": "99999"}), "ufOab"),
    (lambda: consulta_livre({"texto": "x", "meio": "Z"}), "D ou E"),
    (lambda: criar(tipo="xyz"), "tipo"),
])
def test_combinacoes_invalidas_sao_recusadas(djen, fabrica, trecho):
    with pytest.raises(ConsultaInvalida, match=trecho):
        fabrica()


def test_registro_e_resumo_sem_dados_pessoais(djen):
    c = consulta_oab("99999", "BA")
    assert re.fullmatch(r"djen:oab:[0-9a-f]{12}", c.alvo_registro())
    assert c.resumo_sem_dados_pessoais() == "oab:BA:***99"
    p = consulta_parte("Maria Exemplo", "TJBA", "2026-11-01", "2026-11-30")
    assert "Maria" not in p.alvo_registro() + p.resumo_sem_dados_pessoais()
    assert consulta_processo(NUM).resumo_sem_dados_pessoais() == "processo:1234567-33..."


# ---------- cliente: paginação, ritmo, 429, erros ----------

async def test_paginacao_count_250_em_3_paginas(djen, store):
    cli, rel = novo_cliente(djen, store)
    pags = paginas_sinteticas(250)
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(side_effect=[resp(p) for p in pags])
        r = await cli.buscar(consulta_processo(NUM))
    assert [c.request.url.params["pagina"] for c in rota.calls] == ["1", "2", "3"]
    assert all(c.request.url.params["itensPorPagina"] == "100" for c in rota.calls)
    assert (r.count, len(r.itens_brutos), r.paginas, r.requisicoes, r.truncado) == (250, 250, 3, 3, False)
    assert rel.esperas == [3.2, 3.2]  # ritmo mínimo entre as requisições
    assert rota.calls[0].request.headers["user-agent"].startswith("bot-aed/")


async def test_teto_de_paginas_marca_truncado(djen, store):
    cli, _ = novo_cliente(djen, store, djen_max_paginas=2)
    pags = paginas_sinteticas(250)
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(side_effect=[resp(p) for p in pags])
        r = await cli.buscar(consulta_processo(NUM))
    assert rota.call_count == 2 and r.truncado and len(r.itens_brutos) == 200
    assert any("truncado" in a for a in r.avisos)


async def test_aviso_do_teto_de_10_mil_da_api(djen, store):
    cli, _ = novo_cliente(djen, store, djen_max_paginas=1)
    pag = paginas_sinteticas(100)[0] | {"count": 10000}
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(pag))
        r = await cli.buscar(consulta_processo(NUM))
    assert r.truncado and any("10.000" in a for a in r.avisos)


async def test_pagina_vazia_encerra(djen, store):
    cli, _ = novo_cliente(djen, store)
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(side_effect=[
            resp(paginas_sinteticas(100)[0] | {"count": 150}), resp({"status": "success", "count": 150, "items": []})])
        r = await cli.buscar(consulta_processo(NUM))
    assert rota.call_count == 2 and not r.truncado and any("devolveu 100" in a for a in r.avisos)


async def test_429_espera_e_tenta_de_novo(djen, store):
    cli, rel = novo_cliente(djen, store)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(side_effect=[
            resp({"message": "Too Many"}, 429, restante="0"), resp(fixture("comunicacoes_processo"))])
        r = await cli.buscar(consulta_processo(NUM))
    assert r.count == 4 and r.requisicoes == 2
    assert 60.0 in rel.esperas
    assert [x["status"] for x in store.chamadas_externas()] == ["limite", "ok"]


async def test_429_duas_vezes_gera_limite_djen(djen, store):
    cli, rel = novo_cliente(djen, store)
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(return_value=resp({"message": "x"}, 429, restante="0"))
        with pytest.raises(LimiteDJEN, match="duas vezes"):
            await cli.buscar(consulta_processo(NUM))
    assert rota.call_count == 2 and rel.esperas.count(60.0) == 1


async def test_5xx_e_timeout_tentam_uma_vez_mais(djen, store):
    cli, rel = novo_cliente(djen, store)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(side_effect=[
            httpx.Response(502, text="bad gateway"), resp(fixture("comunicacoes_vazio"))])
        r = await cli.buscar(consulta_processo(NUM))
    assert r.count == 0 and 5.0 in rel.esperas
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(side_effect=httpx.ReadTimeout("lento"))
        with pytest.raises(ErroDJEN, match="não respondeu"):
            await cli.buscar(consulta_processo(NUM), sem_cache=True)
    assert [x["status"] for x in store.chamadas_externas()][-2:] == ["erro", "erro"]


async def test_400_nao_tenta_de_novo(djen, store):
    cli, _ = novo_cliente(djen, store)
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(
            return_value=httpx.Response(400, json={"message": "parâmetro inválido"}))
        with pytest.raises(ErroDJEN, match="parâmetro inválido"):
            await cli.buscar(consulta_processo(NUM))
    assert rota.call_count == 1


async def test_ritmo_espera_janela_quando_restam_poucas(djen, store):
    cli, rel = novo_cliente(djen, store)
    pags = paginas_sinteticas(300)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(side_effect=[
            resp(pags[0], restante="10"), resp(pags[1], restante="2"), resp(pags[2], restante="1")])
        await cli.buscar(consulta_processo(NUM))
    # 1ª -> 2ª: intervalo mínimo; 2ª -> 3ª: restavam 2, espera completar 60 s desde a 1ª
    assert rel.esperas[0] == 3.2 and rel.esperas[1] == pytest.approx(60 - 3.2)


async def test_ritmo_compartilhado_entre_clientes(djen, store):
    rel = RelogioFalso()
    ritmo = Ritmo(3.2)
    a = ClienteDJEN(djen, store, tabela_padrao(), CacheDJEN(djen.dir_cache_djen), relogio=rel, ritmo=ritmo)
    b = ClienteDJEN(djen, store, tabela_padrao(), CacheDJEN(djen.dir_cache_djen), relogio=rel, ritmo=ritmo)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_vazio")))
        await a.buscar(consulta_processo(NUM), sem_cache=True)
        await b.buscar(consulta_processo(NUM), sem_cache=True)
    assert rel.esperas == [3.2]


# ---------- cache ----------

def _envelhecer(settings, minutos: float) -> None:
    for p in settings.dir_cache_djen.glob("*.json"):
        d = json.loads(p.read_text())
        velho = datetime.fromisoformat(d["coletado_em"].replace("Z", "+00:00")) - timedelta(minutes=minutos)
        d["coletado_em"] = velho.isoformat().replace("+00:00", "Z")
        p.write_text(json.dumps(d))


async def test_cache_ttl_hoje_e_passado(djen, store):
    cli, _ = novo_cliente(djen, store)
    hoje = consulta_oab("99999", "BA")  # até hoje: 30 min
    passado = consulta_oab("99999", "BA", desde="2026-11-01", ate="2026-11-30")  # passado: 24 h
    with respx.mock() as m:
        rota = m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_oab")))
        assert not (await cli.buscar(hoje)).do_cache
        assert not (await cli.buscar(passado)).do_cache
        assert (await cli.buscar(hoje)).do_cache and (await cli.buscar(passado)).do_cache
        assert rota.call_count == 2
        _envelhecer(djen, 31)
        assert not (await cli.buscar(hoje)).do_cache  # expirou (30 min)
        assert (await cli.buscar(passado)).do_cache  # ainda vale (24 h)
        assert not (await cli.buscar(passado, sem_cache=True)).do_cache
        assert rota.call_count == 4
        r = await cli.buscar(passado)
    assert r.do_cache and r.requisicoes == 0 and r.count == 4


# ---------- registro sem dados pessoais ----------

async def test_external_calls_sem_dado_pessoal(djen, store):
    cli, _ = novo_cliente(djen, store)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_oab")))
        await cli.buscar(consulta_oab("99999", "BA"))
        await cli.buscar(consulta_parte("MARIA EXEMPLO DE SOUZA", "TJBA", "2026-11-01", "2026-11-30"))
    linhas = store.chamadas_externas()
    assert len(linhas) == 2 and {x["provider"] for x in linhas} == {"djen"}
    assert all(x["cost_usd"] == 0 and x["units"] == 1 for x in linhas)
    proibidos = ["99999", "MARIA", "EXEMPLO", "SOUZA", "FICTICIA"]
    for linha in linhas:
        texto = json.dumps(linha, ensure_ascii=False, default=str).upper()
        assert not [p for p in proibidos if p in texto], linha
    assert custo_externo("djen", 1000) == 0


# ---------- normalização ----------

def test_limpar_texto_entidades_tags_e_quebras():
    t = limpar_texto("<b>SENTEN&Ccedil;A</b><br>Designada para 20 de Janeiro &agrave;s 09:30<p>Par&aacute;grafo</p>"
                     "&lt;não é tag&gt;   com   espaços")
    assert t == "SENTENÇA\nDesignada para 20 de Janeiro às 09:30\nParágrafo\n<não é tag> com espaços"


def test_normalizacao_das_fixtures(djen):
    itens = fixture("comunicacoes_processo")["items"] + fixture("comunicacoes_oab")["items"]
    coms = normalizar_itens(itens, djen.djen_base_url)
    ids = [c.id for c in coms]
    assert len(ids) == len(set(ids)) == len(itens) - 1  # 910004 repetida
    assert [c.data_disponibilizacao for c in coms] == sorted(c.data_disponibilizacao for c in coms)
    aud = next(c for c in coms if c.id == 910001)
    assert "às 09:30" in aud.texto and "&agrave;" in aud.texto_bruto
    assert aud.url_certidao == f"{djen.djen_base_url}/comunicacao/ExemploHash910001/certidao"
    canc = [c for c in coms if not c.ativa]
    assert [c.id for c in canc] == [910003] and canc[0].motivo_cancelamento
    sent = next(c for c in coms if c.id == 910004)
    assert "<b>" not in sent.texto and "<u>" not in sent.texto and len(sent.advogados) == 2

    procs = agrupar_por_processo(coms)
    assert len(procs) == 3
    assert procs[0].ultima_data >= procs[1].ultima_data >= procs[2].ultima_data
    p1 = next(p for p in procs if p.numero_formatado == NUM)
    assert len(p1.comunicacoes) == 4 and len(p1.canceladas) == 1 and p1.tribunal == "TJBA"
    assert len({(x.nome, x.polo) for x in p1.partes}) == len(p1.partes)
    trt = next(p for p in procs if p.tribunal == "TRT5")
    assert trt.numero_formatado == "1111111-65.2026.5.05.0011"
    edital = next(p for p in procs if p.numero_formatado.startswith("7654321"))
    assert {c.meio for c in edital.comunicacoes} == {"D", "E"}


# ---------- fluxo e CLI ----------

def test_cli_processo_sem_ia_contra_mock(djen, store, capsys, monkeypatch):
    from app.__main__ import main

    monkeypatch.setattr(config, "get_settings", lambda: djen.model_copy(update={"djen_intervalo_min_s": 0}))
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_processo")))
        assert main(["djen", "processo", NUM, "--sem-ia"]) == 0
    out = capsys.readouterr().out
    assert "[ok]" in out and "4 comunicações em 1 processo" in out
    pasta = Path(re.search(r"pasta: (.+)", out).group(1))
    assert pasta.name.endswith(f"_djen_processo_{NUM}")
    assert sorted(p.name for p in pasta.iterdir()) == ["consulta.json", "fonte.json", "metadados.json", "resumo.md"]
    resumo = (pasta / "resumo.md").read_text()
    assert "CANCELADA" in resumo and "20 de Janeiro de 2027 às 09:30" in resumo and "certidao" in resumo
    meta = json.loads((pasta / "metadados.json").read_text())
    assert meta["fluxo"] == "djen_processo" and meta["djen"]["requisicoes"] == 1 and meta["ia"]["chamada"] is False
    assert meta["consulta"] == "processo:1234567-33..." and meta["custo_total_usd"] == 0
    fonte = json.loads((pasta / "fonte.json").read_text())
    assert len(fonte["processos"][0]["comunicacoes"]) == 4
    assert "texto_bruto" in fonte["processos"][0]["comunicacoes"][0]
    externas = store.chamadas_externas(meta["trace_id"])
    assert len(externas) == 1 and externas[0]["agent_name"] == "fonte_djen"


def test_cli_oab_sem_resultado_nao_chama_ia(djen, store, capsys, monkeypatch):
    # Fase 8 (D-053): sem --sem-ia a IA é o padrão; consulta vazia gera o relatório sem chamar a IA.
    from app.__main__ import main

    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_vazio")))
        assert main(["djen", "oab", "99999", "BA"]) == 0
    out = capsys.readouterr().out
    assert "[vazio]" in out and "oab:BA:***99" in out
    assert json.loads(Path(re.search(r"pasta: (.+)", out).group(1), "metadados.json").read_text())["ia"]["chamada"] is False
    pasta = Path(re.search(r"pasta: (.+)", out).group(1))
    assert pasta.name.endswith("_djen_oab_BA99999")
    assert "Nada publicado" in (pasta / "resumo.md").read_text()


def test_cli_consulta_recusada_nao_chama_api(djen, capsys):
    from app.__main__ import main

    with respx.mock(assert_all_called=False) as m:
        rota = m.get(url__startswith=djen.djen_base_url)
        assert main(["djen", "processo", "1234567-34.2026.8.05.0001", "--sem-ia"]) == 2
        assert main(["djen", "parte", "Maria", "--tribunal", "TJBA", "--desde", "2026-11-01", "--ate", "2026-11-30"]) == 2
        assert main(["djen", "consultar", "--filtro", "meio=E"]) == 2
    assert rota.call_count == 0
    assert capsys.readouterr().out.count("Consulta recusada") == 3
    assert not djen.dir_saidas.exists()


def test_cli_parte_avisa_homonimos_e_pasta_sem_nome(djen, capsys):
    from app.__main__ import main

    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp(fixture("comunicacoes_processo")))
        assert main(["djen", "parte", "MARIA EXEMPLO DE SOUZA", "--tribunal", "TJBA",
                     "--desde", "2026-12-01", "--ate", "2026-12-09", "--sem-ia"]) == 0
    pasta = Path(re.search(r"pasta: (.+)", capsys.readouterr().out).group(1))
    assert "MARIA" not in str(pasta).upper() and "_djen_parte_TJBA_" in pasta.name
    assert "homônimos" in (pasta / "resumo.md").read_text()


async def test_fluxo_erro_do_djen_gera_pasta_explicada(djen, store):
    from app.fluxos.djen import consultar

    cli, _ = novo_cliente(djen, store)
    with respx.mock() as m:
        m.get(url__startswith=djen.djen_base_url).mock(return_value=resp({"message": "x"}, 429, restante="0"))
        r = await consultar(consulta_processo(NUM), cliente=cli, store=store)
    assert r.status == "erro_fonte" and "limite" in r.metadados["djen"]["erro"]
    assert "não concluída" in Path(r.pasta, "relatorio.md").read_text()  # Fase 8: relatorio.md no tipo processo
    assert not Path(r.pasta, "fonte.json").exists()


def test_cli_tribunais(djen, capsys):
    from app.__main__ import main

    with respx.mock() as m:
        rota = m.get(f"{djen.djen_base_url}/comunicacao/tribunal").mock(return_value=resp(fixture("tribunais")))
        assert main(["djen", "tribunais", "--uf", "BA"]) == 0
        assert main(["djen", "tribunais"]) == 0
    out = capsys.readouterr().out
    assert "TJBA" in out and "TRT5" in out and "(do cache)" in out and rota.call_count == 1


def test_custos_por_url_ignora_djen(djen, store):
    store.registrar_externo(provider="djen", ctx=None, target="djen:oab:abc", units=1, pricing_version="t", cost_usd=0)
    assert not [x for x in store.custos(por="url") if "djen" in str(x["chave"])]
    assert [x for x in store.custos(por="origem") if x["origem"] == "djen"]


# ---------- arquitetura e privacidade ----------

def test_so_cliente_py_chama_o_djen():
    for p in (RAIZ / "app").rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        if p.name != "config.py":
            assert "comunicaapi.pje.jus.br" not in t, p
        if p != RAIZ / "app" / "fontes" / "djen" / "cliente.py":
            assert "AsyncClient(" not in t or p.name == "jina.py", p


def _versionados() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=RAIZ, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git indisponível")
    return [RAIZ / x for x in out.decode().split("\0") if x]


def test_nenhum_dado_das_amostras_reais_em_arquivo_versionado():
    """Seção 10: falha se um arquivo versionado tiver hash, id, número ou nome das amostras reais."""
    arquivos = sorted(AMOSTRAS.glob("*/*.json"))
    if not arquivos:
        pytest.skip("sem amostras reais em data/amostras/djen/ (fora do git)")
    valores: set[str] = set()
    for f in arquivos:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for it in d.get("items", []) if isinstance(d, dict) else []:
            for k in ("hash", "id", "numero_processo", "numeroprocessocommascara"):
                if it.get(k):
                    valores.add(str(it[k]))
            valores |= {x["nome"] for x in it.get("destinatarios") or [] if len(x.get("nome") or "") >= 10}
            valores |= {(a.get("advogado") or {}).get("nome") or "" for a in it.get("destinatarioadvogados") or []}
    valores = {v for v in valores if len(v) >= 6}
    padrao = re.compile("|".join(re.escape(v) for v in sorted(valores, key=len, reverse=True)))
    achados = []
    for p in _versionados():
        if not p.is_file() or p.stat().st_size > 5_000_000:
            continue
        try:
            t = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if padrao.search(t):
            achados.append(str(p.relative_to(RAIZ)))
    assert not achados, f"dados das amostras reais em arquivos versionados: {achados}"
