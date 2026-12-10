"""Fase 3: subagente jurídico com backend falso, backends com subprocess/SDK simulados."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.nucleo.config import RAIZ
from app.nucleo.ia import backends as bk
from app.nucleo.ia.motor import extrair_json
from app.nucleo.ia.prompts import carregar_prompt
from app.nucleo.ia.verificacao import normalizar_texto, trecho_existe
from app.web.schema import RelatorioIA
from app.web.relatorio_pagina import (
    INSTRUCAO_FINAL,
    analisar_conteudo,
    montar_mensagem,
    preparar_conteudo,
    validar_resposta,
)
from app.nucleo.usage import context
from app.nucleo.usage.pricing import tabela_padrao

from ..conftest import FIXTURES_JINA
from ..fakes import BackendFalso, relatorio_valido

EXAMPLE = json.loads((FIXTURES_JINA / "example_com.json").read_text())["data"]["content"]
WIKI = json.loads((FIXTURES_JINA / "pt_wikipedia_org_wiki_brasil.json").read_text())["data"]["content"]


async def _analisar(backend, conteudo=EXAMPLE, max_tokens=95_000):
    return await analisar_conteudo(
        backend, system="SYS", versao_prompt="subagente_juridico_v1", modelo="haiku",
        url_final="https://example.com/", titulo="Example Domain", coletado_em="2026-12-10T03:55:30Z",
        conteudo=conteudo, max_tokens_entrada=max_tokens,
    )


def test_prompt_v1_igual_ao_da_especificacao():
    p = carregar_prompt(RAIZ / "prompts", "subagente_juridico_v1")
    sistema = (RAIZ / "SISTEMA.md").read_text()
    bloco = re.findall(r"```text\n(.*?)```", sistema.split("### 7.2")[1], re.S)[0]
    assert p == bloco
    assert "Responda APENAS com um objeto JSON" in p


def test_mensagem_do_usuario_no_formato():
    c = preparar_conteudo("abc", 95_000)
    m = montar_mensagem("https://x.com.br/", "Título", "2026-12-10T00:00:00Z", c)
    assert m.startswith("URL: https://x.com.br/\nTítulo informado pelo extrator: Título\n")
    assert "Conteúdo parcial: não\n\n<pagina>\nabc\n</pagina>\n\n" in m
    assert m.endswith(INSTRUCAO_FINAL)


async def test_json_valido():
    b = BackendFalso([relatorio_valido()])
    r = await _analisar(b)
    assert r.status == "ok" and r.tentativas == 1
    assert r.relatorio.relevancia_juridica == "nenhuma"
    assert r.relatorio.informacoes_uteis[0].trecho_verificado is True
    assert r.trechos_nao_verificados == 0
    assert not r.parcial and r.pct_analisado == 100.0
    assert b.chamadas[0]["modelo"] == "claude-haiku-5-5"
    assert "<pagina>\n" + EXAMPLE in b.chamadas[0]["user"]


async def test_json_em_bloco_de_codigo():
    texto = "```json\n" + json.dumps(relatorio_valido()) + "\n```"
    r = await _analisar(BackendFalso([texto]))
    assert r.status == "ok" and r.tentativas == 1


def test_extrair_json_com_texto_em_volta():
    assert extrair_json('Aqui está:\n{"a": 1}\nPronto.') == '{"a": 1}'
    assert extrair_json("```\n{\"a\": 1}\n```") == '{"a": 1}'


async def test_json_invalido_nova_tentativa_e_sucesso():
    b = BackendFalso(["isso não é json", relatorio_valido()])
    r = await _analisar(b)
    assert r.status == "ok" and r.tentativas == 2
    assert len(r.respostas) == 2 and len(r.erros_validacao) == 1
    segunda = b.chamadas[1]["user"]
    assert "<resposta_anterior>\nisso não é json" in segunda
    assert "<erro_de_validacao>" in segunda
    assert "<pagina>" in segunda  # reenviou a página


async def test_json_invalido_duas_vezes_vira_erro_formato():
    b = BackendFalso(["nada", '{"titulo": "x"}'])
    r = await _analisar(b)
    assert r.status == "erro_formato"
    assert r.relatorio is None
    assert "nada" in r.resposta_bruta and '{"titulo": "x"}' in r.resposta_bruta
    assert len(b.chamadas) == 2
    assert "tipo_fonte" in r.erros_validacao[1]


async def test_trecho_inexistente_marcado():
    rel = relatorio_valido(informacoes_uteis=[
        {"categoria": "contato", "descricao": "CNPJ", "trecho": "CNPJ 12.345.678/0001-90"},
        {"categoria": "outro", "descricao": "ok", "trecho": "avoid relying on it for testing"},
    ])
    r = await _analisar(BackendFalso([rel]))
    infos = r.relatorio.informacoes_uteis
    assert [i.trecho_verificado for i in infos] == [False, True]
    assert r.trechos_nao_verificados == 1


def test_trecho_tolerante_a_espacos_markdown_aspas_e_reticencias():
    fonte = normalizar_texto("Preço: **R$ 1.299,00**\n\nem até  10x [sem juros](https://x.com/j) “no cartão”.")
    assert trecho_existe("Preço: R$ 1.299,00 em até 10x sem juros", fonte)
    assert trecho_existe('"no cartão"', fonte)
    assert trecho_existe("Preço: R$ 1.299,00 ... no cartão", fonte)
    assert not trecho_existe("no cartão ... Preço", fonte)  # ordem importa
    assert not trecho_existe("R$ 999,00", fonte)
    assert not trecho_existe("", fonte)


def test_corte_em_95_mil_tokens_wikipedia():
    c = preparar_conteudo(WIKI, 95_000, 2.0)
    assert c.parcial
    assert c.caracteres_analisados <= 190_000
    assert c.caracteres_analisados > 180_000  # cortou perto do limite, em fim de parágrafo
    assert WIKI[c.caracteres_analisados:].startswith("\n") or WIKI[:c.caracteres_analisados + 2].endswith("\n\n")
    assert c.pct_analisado == round(100 * c.caracteres_analisados / len(WIKI), 1)
    assert 36 <= c.pct_analisado <= 39  # SISTEMA.md: "cerca de 39%"
    assert c.tokens_estimados_total == pytest.approx(len(WIKI) / 2, abs=1)


def test_padrao_1_5_caracteres_por_token_wikipedia():
    c = preparar_conteudo(WIKI, 95_000)
    assert c.caracteres_analisados <= 142_500
    assert 27 <= c.pct_analisado <= 29


def test_sem_corte_quando_cabe():
    c = preparar_conteudo("a" * 190_000, 95_000, 2.0)
    assert not c.parcial and c.pct_analisado == 100.0
    c2 = preparar_conteudo("a" * 190_001, 95_000, 2.0)
    assert c2.parcial


async def test_parcial_informado_na_mensagem():
    b = BackendFalso([relatorio_valido(informacoes_uteis=[])])
    r = await _analisar(b, conteudo=WIKI)
    assert r.parcial
    pct = f"{r.pct_analisado:.0f}"
    assert f"Conteúdo parcial: sim, {pct}% do total" in b.chamadas[0]["user"]
    assert len(b.chamadas[0]["user"]) < 95_000 * 1.5 + 2_000


def test_schema_tolerante_a_acentos_e_limites():
    d = relatorio_valido(
        relevancia_juridica="Média", tipo_fonte="Órgão público",
        informacoes_uteis=[{"categoria": "Oferta/Preço", "descricao": f"i{i}", "trecho": "t"} for i in range(12)],
        pontos_de_atencao=[{"descricao": "p", "fundamento_possivel": None, "nivel": "Indício"}] * 7,
        responsavel=None, datas_relevantes=None,
    )
    r = RelatorioIA.model_validate(d)
    assert r.relevancia_juridica == "media" and r.tipo_fonte == "orgao_publico"
    assert r.informacoes_uteis[0].categoria == "oferta_preco"
    assert len(r.informacoes_uteis) == 10 and len(r.pontos_de_atencao) == 6
    assert r.pontos_de_atencao[0].nivel == "indicio"
    assert len(r.limitacoes) == 2
    assert r.responsavel.nome is None and r.datas_relevantes == []


def test_schema_recusa_campo_obrigatorio_ausente():
    d = relatorio_valido()
    del d["resumo"]
    with pytest.raises(Exception):
        validar_resposta(json.dumps(d))
    with pytest.raises(Exception):
        validar_resposta(json.dumps(relatorio_valido(relevancia_juridica="altíssima")))


# ---------- backends (sem chamada real) ----------

class _ProcFalso:
    def __init__(self, saida: dict, returncode: int = 0):
        self.saida = saida
        self.returncode = returncode
        self.stdin_recebido = None

    async def communicate(self, entrada=None):
        self.stdin_recebido = entrada
        return json.dumps(self.saida).encode(), b""

    def kill(self):
        pass

    async def wait(self):
        return 0


SAIDA_CLI = json.loads((RAIZ / "experimentos/2026-12-09-jina-subagente/runs/haiku__wikipedia_cdc.json").read_text())


async def test_claude_cli_comando_cwd_e_registro(settings, store, monkeypatch):
    chamadas = []
    proc = _ProcFalso(SAIDA_CLI)

    async def falso_exec(*cmd, **kw):
        chamadas.append((cmd, kw))
        if "--version" in cmd:
            return _ProcVersao()
        return proc

    class _ProcVersao:
        async def communicate(self, entrada=None):
            return b"2.1.341 (Claude Code)\n", b""

    monkeypatch.setattr(bk.asyncio, "create_subprocess_exec", falso_exec)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-nao-usar")
    b = bk.ClaudeCliBackend(settings, store, tabela_padrao())
    user = "URL: x\n\n<pagina>\nconteudo\n</pagina>\n\n" + INSTRUCAO_FINAL
    async with context.trace(feature="t"):
        async with context.subagent("subagente_juridico") as ctx:
            r = await b.gerar("PROMPT SISTEMA", user, "haiku")
    cmd, kw = chamadas[-1]
    assert cmd[:3] == ("claude", "-p", INSTRUCAO_FINAL)
    assert cmd[cmd.index("--system-prompt") + 1] == "PROMPT SISTEMA"
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--model") + 1] == "claude-haiku-5-5"
    assert "--no-session-persistence" in cmd and cmd[cmd.index("--output-format") + 1] == "json"
    assert not Path(kw["cwd"]).resolve().is_relative_to(RAIZ)  # fora do projeto
    assert "ANTHROPIC_API_KEY" not in kw["env"]
    assert proc.stdin_recebido.decode().startswith("URL: x\n\n<pagina>")
    assert INSTRUCAO_FINAL not in proc.stdin_recebido.decode()
    assert r.texto.startswith("RESUMO:")
    assert r.custo_usd == pytest.approx(SAIDA_CLI["total_cost_usd"])
    assert r.custo_recalculado_usd == pytest.approx(SAIDA_CLI["total_cost_usd"], abs=1e-12)
    assert r.custo_api_sem_cache_usd < r.custo_usd  # cache de 1h custa 2x a entrada
    linhas = store.chamadas_llm(ctx.trace_id)
    assert len(linhas) == 1
    l = linhas[0]
    assert l["origin"] == "bot_sdk" and l["agent_name"] == "subagente_juridico"
    assert l["cache_write_1h_tokens"] == 8218 and l["output_tokens"] == 782
    assert l["cost_bot_estimated_usd"] == pytest.approx(r.custo_api_sem_cache_usd)
    assert l["claude_code_version"] == "2.1.341"


async def test_claude_cli_erro_vira_erro_ia(settings, store, monkeypatch):
    saida = {**SAIDA_CLI, "is_error": True, "subtype": "error_during_execution", "result": "falhou"}

    async def falso_exec(*cmd, **kw):
        if "--version" in cmd:
            return _ProcFalso({})
        return _ProcFalso(saida, returncode=1)

    monkeypatch.setattr(bk.asyncio, "create_subprocess_exec", falso_exec)
    b = bk.ClaudeCliBackend(settings, store, tabela_padrao())
    with pytest.raises(bk.ErroIA):
        await b.gerar("s", "u\nx", "haiku")


async def test_anthropic_api_backend_com_cliente_falso(settings, store):
    class Msgs:
        async def create(self, **kw):
            self.kw = kw
            return SimpleNamespace(
                id="msg_123", model="claude-sonnet-5-5", stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text='{"ok": true}')],
                usage=SimpleNamespace(model_dump=lambda: {"input_tokens": 1000, "output_tokens": 100,
                                                          "cache_creation_input_tokens": 0,
                                                          "cache_read_input_tokens": 0}),
            )

    msgs = Msgs()
    b = bk.AnthropicApiBackend(settings, store, tabela_padrao(), client=SimpleNamespace(messages=msgs))
    async with context.trace() as t:
        r = await b.gerar("SYS", "USER", "sonnet")
    assert msgs.kw["model"] == "claude-sonnet-5-5" and msgs.kw["system"] == "SYS"
    assert msgs.kw["max_tokens"] == 4000
    assert r.custo_usd == pytest.approx((1000 * 2 + 100 * 10) / 1e6)
    l = store.chamadas_llm(t.trace_id)[0]
    assert l["origin"] == "bot_api" and l["message_id"] == "msg_123"


def test_anthropic_api_sem_chave(settings, store):
    b = bk.AnthropicApiBackend(settings, store, tabela_padrao())
    with pytest.raises(bk.ErroIA, match="ANTHROPIC_API_KEY"):
        b._cliente()


# ---------- arquitetura ----------

def _fontes_app():
    return {p: p.read_text() for p in (RAIZ / "app").rglob("*.py")}


def test_so_jina_py_chama_o_jina():
    # D-051: o cliente do DJEN (app/djen/cliente.py) também usa httpx; cada API só no seu
    # ponto de saída (Jina em jina.py, DJEN em cliente.py: ver test_fase7_djen).
    clientes_http = {RAIZ / "app" / "web" / "extracao" / "jina.py", RAIZ / "app" / "djen" / "cliente.py"}
    for p, t in _fontes_app().items():
        if p.name != "jina.py":
            assert "r.jina.ai" not in t, p
        if p not in clientes_http:
            assert "import httpx" not in t, p


def test_so_backends_py_chama_a_ia():
    for p, t in _fontes_app().items():
        if p.name != "backends.py":
            assert not re.search(r"^\s*(import anthropic|from anthropic)", t, re.M), p
            assert "messages.create" not in t, p
            assert "create_subprocess_exec" not in t, p


def test_trecho_literal_com_link_markdown_cortado():
    from app.nucleo.ia.verificacao import normalizar_simples

    fonte = "Rodapé: [Condições de Uso](https://x.com.br/cou?a=1&b_=2) | [Privacidade](https://x.com.br/p)"
    trecho = "Condições de Uso](https://x.com.br/cou?a=1&b_=2)"
    assert not trecho_existe(trecho, normalizar_texto(fonte))  # só a forma sem markdown falharia
    assert trecho_existe(trecho, normalizar_texto(fonte), normalizar_simples(fonte))
    # valor trocado continua sendo pego (caso real do Sonnet na Amazon)
    fonte2 = "De:R$4.799,90 R$4.799,90 16% off"
    assert not trecho_existe("De:R$4.799,90 R$3.999,90 16% off", normalizar_texto(fonte2), normalizar_simples(fonte2))


def test_trecho_com_palavras_quebradas_na_fonte():
    from app.nucleo.ia.verificacao import normalizar_simples

    fonte = "I  I - fornecer ferramentas  eficazes  nas etapas  ante  riores à finalização  ;"
    trecho = "II - fornecer ferramentas eficazes nas etapas anteriores à finalização;"
    assert trecho_existe(trecho, normalizar_texto(fonte), normalizar_simples(fonte))
    assert not trecho_existe("II - fornecer ferramentas ineficazes", normalizar_texto(fonte), normalizar_simples(fonte))
