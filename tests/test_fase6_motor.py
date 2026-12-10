"""Fase 6: modelos trocáveis por tarefa, motor de IA genérico e fachadas de compatibilidade.

Sem rede: a IA é sempre um backend falso e a página vem do cache semeado.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

from app import pipeline
from app.config import RAIZ
from app.ia import modelos
from app.ia.backends import BACKENDS, RespostaIA, criar_backend
from app.ia.modelos import ErroConfigModelos, ModeloResolvido, carregar_config, resolver
from app.ia.motor import SEPARADOR_TENTATIVAS, executar_tarefa
from app.ia.tarefas.base import Preparacao, Verificacao
from app.ia.verificacao import FonteConferivel
from app.usage.pricing import ModeloDesconhecido, carregar_tabela, tabela_padrao

from .fakes import BackendFalso, relatorio_valido

MODELOS_YAML = RAIZ / "config" / "modelos.yaml"
PRICING_YAML = RAIZ / "config" / "pricing.yaml"


@pytest.fixture
def semeado(settings, store):
    from scripts.seed import semear

    semear()
    return store


def _yaml_modelos(tmp_path: Path, **mudancas) -> Path:
    """Cópia do modelos.yaml real com mudanças (chaves de primeiro nível substituídas)."""
    dados = yaml.safe_load(MODELOS_YAML.read_text(encoding="utf-8"))
    dados.update(mudancas)
    p = tmp_path / "modelos.yaml"
    p.write_text(yaml.safe_dump(dados, allow_unicode=True), encoding="utf-8")
    return p


# ---------- configuração ----------

def test_todo_modelo_do_yaml_tem_preco():
    cfg = carregar_config(MODELOS_YAML)
    tabela = carregar_tabela(PRICING_YAML, MODELOS_YAML)
    assert cfg.modelos, "modelos.yaml sem modelos"
    for apelido, m in cfg.modelos.items():
        assert m["modelo"] in tabela.modelos, f"{apelido} -> {m['modelo']} sem preço em pricing.yaml"
        assert m["provedor"] in cfg.provedores, f"provedor de {apelido} sem backends"


def test_tarefas_do_yaml_sao_consistentes():
    cfg = carregar_config(MODELOS_YAML)
    assert "relatorio_pagina" in cfg.tarefas
    for nome, t in cfg.tarefas.items():
        assert t["modelo"] in cfg.modelos, f"tarefa {nome}: modelo padrão deve ser um apelido conhecido"
        assert (RAIZ / "prompts" / f"{t['versao_prompt']}.md").is_file(), f"tarefa {nome}: prompt ausente"
        assert int(t["max_tokens_saida"]) > 0
    for backends in cfg.provedores.values():
        for b in backends:
            assert b in BACKENDS, f"backend {b} listado em modelos.yaml mas não registrado"


def test_apelidos_sairam_do_pricing_e_vem_do_modelos_yaml():
    assert "aliases" not in yaml.safe_load(PRICING_YAML.read_text(encoding="utf-8"))
    t = tabela_padrao()
    assert t.resolver_modelo("sonnet") == "claude-sonnet-5-5"
    assert t.resolver_modelo("opus") == "claude-opus-5-5"


# ---------- resolução do modelo (precedência da seção 4.1) ----------

def test_padrao_vem_do_yaml(settings):
    r = resolver("relatorio_pagina", settings=settings)
    assert r == ModeloResolvido(apelido="haiku", provedor="anthropic", modelo="claude-haiku-5-5",
                                backend="claude_cli", max_tokens_saida=4000, versao_prompt="subagente_juridico_v1")


def test_precedencia_completa(settings):
    s = settings.model_copy(update={"llm_modelo": "opus"})
    assert resolver("relatorio_pagina", settings=s).modelo == "claude-opus-5-5"  # LLM_MODELO > YAML
    s = s.model_copy(update={"llm_modelo_relatorio_pagina": "sonnet"})
    assert resolver("relatorio_pagina", settings=s).modelo == "claude-sonnet-5-5"  # por tarefa > LLM_MODELO
    assert resolver("relatorio_pagina", "haiku", settings=s).modelo == "claude-haiku-5-5"  # --modelo > tudo


def test_variavel_de_ambiente_por_tarefa_para_tarefa_nova(settings, tmp_path, monkeypatch):
    tarefas = {"relatorio_pagina": {"modelo": "haiku", "max_tokens_saida": 10, "versao_prompt": "x"},
               "tarefa_nova": {"modelo": "haiku", "max_tokens_saida": 10, "versao_prompt": "x"}}
    cfg = carregar_config(_yaml_modelos(tmp_path, tarefas=tarefas))
    monkeypatch.setenv("LLM_MODELO_TAREFA_NOVA", "sonnet")
    assert resolver("tarefa_nova", settings=settings, cfg=cfg).modelo == "claude-sonnet-5-5"
    assert resolver("relatorio_pagina", settings=settings, cfg=cfg).modelo == "claude-haiku-5-5"


@pytest.mark.parametrize("pedido", ["sonnet", "claude-sonnet-5-5", "claude-sonnet-5-5-20261201"])
def test_apelido_id_completo_e_id_com_data(settings, pedido):
    r = resolver("relatorio_pagina", pedido, settings=settings)
    assert (r.apelido, r.modelo, r.provedor) == ("sonnet", "claude-sonnet-5-5", "anthropic")


def test_apelido_desconhecido(settings):
    with pytest.raises(ModeloDesconhecido):
        resolver("relatorio_pagina", "gpt-qualquer", settings=settings)


def test_modelo_do_yaml_sem_preco(settings, tmp_path):
    p = _yaml_modelos(tmp_path, modelos={"fantasma": {"provedor": "anthropic", "modelo": "claude-fantasma-1"}},
                      tarefas={"relatorio_pagina": {"modelo": "fantasma", "max_tokens_saida": 10, "versao_prompt": "x"}})
    with pytest.raises(ModeloDesconhecido, match="claude-fantasma-1"):
        resolver("relatorio_pagina", settings=settings, cfg=carregar_config(p))


def test_backend_que_nao_atende_o_provedor(settings, tmp_path):
    cfg = carregar_config(_yaml_modelos(tmp_path, provedores={"anthropic": {"backends": ["anthropic_api"]}}))
    with pytest.raises(ErroConfigModelos, match="claude_cli"):
        resolver("relatorio_pagina", settings=settings, cfg=cfg)
    assert resolver("relatorio_pagina", backend="anthropic_api", settings=settings, cfg=cfg).backend == "anthropic_api"


def test_provedor_sem_backend_e_tarefa_sem_config(settings, tmp_path):
    cfg = carregar_config(_yaml_modelos(tmp_path, provedores={}))
    with pytest.raises(ErroConfigModelos, match="sem backends"):
        resolver("relatorio_pagina", settings=settings, cfg=cfg)
    with pytest.raises(ErroConfigModelos, match="tarefa_inexistente"):
        resolver("tarefa_inexistente", settings=settings)


def test_registro_de_backends(settings, store):
    for nome, cls in BACKENDS.items():
        b = criar_backend(nome, settings, store, tabela_padrao())
        assert isinstance(b, cls) and b.nome == nome and b.provedor == "anthropic"
    with pytest.raises(ValueError, match="desconhecido"):
        criar_backend("openai_api", settings, store, tabela_padrao())


# ---------- motor genérico com uma tarefa mínima (que não é o relatório de página) ----------

class Eco(BaseModel):
    palavra: str
    citacao: str
    citacao_verificada: bool | None = None


class TarefaEco:
    """Tarefa falsa mínima: prova que o motor não depende do relatório de página."""

    nome = "eco"
    schema = Eco
    instrucao_final = "Responda só com o JSON."

    def montar_mensagem(self, entrada: str) -> tuple[str, Preparacao]:
        return f"<texto>\n{entrada}\n</texto>\n\n{self.instrucao_final}", Preparacao(texto_fonte=entrada,
                                                                                    detalhes={"n": len(entrada)})

    def verificar(self, resposta: Eco, entrada: str, preparacao: Preparacao) -> Verificacao:
        resposta.citacao_verificada = FonteConferivel(preparacao.texto_fonte).contem(resposta.citacao)
        return Verificacao({"citacao": int(not resposta.citacao_verificada)})


class BackendComMaxTokens(BackendFalso):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.max_tokens_recebidos: list[int | None] = []

    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA:
        self.max_tokens_recebidos.append(max_tokens)
        return await super().gerar(system, user, modelo)


MODELO_ECO = ModeloResolvido(apelido="haiku", provedor="anthropic", modelo="claude-haiku-5-5", backend="falso",
                             max_tokens_saida=123, versao_prompt="eco_v1")


async def test_motor_tarefa_minima_ok_e_verificacao(settings, store):
    ia = BackendComMaxTokens([{"palavra": "azul", "citacao": "O céu é AZUL"}], store)
    r = await executar_tarefa(ia, TarefaEco(), "o céu é azul hoje", MODELO_ECO, "SYS")
    assert r.status == "ok" and r.tarefa == "eco" and r.tentativas == 1
    assert isinstance(r.resposta, Eco) and r.resposta.citacao_verificada is True
    assert r.falhas_verificacao == {"citacao": 0} and r.total_falhas_verificacao == 0
    assert r.versao_prompt == "eco_v1" and r.detalhes_preparacao == {"n": 17}
    assert ia.max_tokens_recebidos == [123]
    assert ia.chamadas[0]["user"].endswith("Responda só com o JSON.")
    assert r.custo_usd > 0 and r.tokens_entrada > 0 and r.tokens_saida > 0


async def test_motor_nova_tentativa_e_falha_de_verificacao(settings, store):
    ia = BackendFalso(["isto não é JSON", {"palavra": "x", "citacao": "frase que não existe"}], store)
    r = await executar_tarefa(ia, TarefaEco(), "texto de origem", MODELO_ECO, "SYS")
    assert r.status == "ok" and r.tentativas == 2 and len(r.erros_validacao) == 1
    assert r.falhas_verificacao == {"citacao": 1} and r.resposta.citacao_verificada is False
    segunda = ia.chamadas[1]["user"]
    assert "<erro_de_validacao>" in segunda and "isto não é JSON" in segunda
    assert segunda.count("Responda só com o JSON.") == 0  # instrução antiga removida
    assert len(r.respostas) == 2 and r.custo_usd == pytest.approx(sum(x.custo_usd for x in r.respostas))


async def test_motor_erro_formato_duas_vezes(settings, store):
    ia = BackendFalso(["nada", {"palavra": 1}], store)
    r = await executar_tarefa(ia, TarefaEco(), "abc", MODELO_ECO, "SYS")
    assert r.status == "erro_formato" and r.resposta is None and r.tentativas == 2
    assert SEPARADOR_TENTATIVAS.strip() in r.resposta_bruta and "citacao" in r.erros_validacao[1]


async def test_motor_backend_antigo_sem_max_tokens(settings, store):
    ia = BackendFalso([{"palavra": "a", "citacao": "abc"}], store)  # gerar(system, user, modelo)
    r = await executar_tarefa(ia, TarefaEco(), "abc", MODELO_ECO, "SYS")
    assert r.status == "ok"


# ---------- o fluxo de página usa o modelo da tarefa ----------

async def test_fluxo_pagina_usa_modelo_da_variavel_por_tarefa(semeado, settings, monkeypatch):
    from app import config

    s = settings.model_copy(update={"llm_modelo_relatorio_pagina": "sonnet"})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    ia = BackendComMaxTokens([relatorio_valido()], semeado)
    r = await pipeline.analisar_url("https://example.com", backend=ia)
    assert r.status == "ok"
    assert ia.chamadas[0]["modelo"] == "claude-sonnet-5-5" and ia.max_tokens_recebidos == [4000]
    meta = json.loads(Path(r.pasta, "metadados.json").read_text())
    assert meta["ia"]["modelo"] == "claude-sonnet-5-5"
    assert meta["ia"]["versao_prompt"] == "subagente_juridico_v1"


async def test_fluxo_pagina_usa_modelo_e_backend_do_yaml(semeado, settings, monkeypatch, tmp_path):
    from app import config

    tarefas = {"relatorio_pagina": {"modelo": "opus", "max_tokens_saida": 777, "versao_prompt": "subagente_juridico_v1"}}
    s = settings.model_copy(update={"arquivo_modelos": _yaml_modelos(tmp_path, tarefas=tarefas),
                                    "llm_backend": "anthropic_api"})
    monkeypatch.setattr(config, "get_settings", lambda: s)
    ia = BackendComMaxTokens([relatorio_valido()], semeado)
    pedidos = []

    def fabrica(nome, *a):
        pedidos.append(nome)
        return ia

    monkeypatch.setattr(pipeline, "criar_backend", fabrica)
    r = await pipeline.analisar_url("https://example.com")
    assert r.status == "ok"
    assert pedidos == ["anthropic_api"]
    assert ia.chamadas[0]["modelo"] == "claude-opus-5-5" and ia.max_tokens_recebidos == [777]


def test_cli_modelo_invalido_sai_com_mensagem(semeado, settings, capsys):
    from app.__main__ import main

    assert main(["analisar", "https://example.com", "--modelo", "gpt-qualquer"]) == 2
    assert "Modelo de IA inválido" in capsys.readouterr().out
    assert not (settings.dir_saidas / "indice.csv").exists()


def test_fachadas_reexportam_o_codigo_novo():
    from app.fluxos import pagina_web
    from app.ia import subagente
    from app.ia.tarefas import relatorio_pagina
    from app.ia import verificacao

    assert subagente.analisar_conteudo is relatorio_pagina.analisar_conteudo
    assert subagente.trecho_existe is verificacao.trecho_existe
    assert pipeline.ResultadoAnalise is pagina_web.ResultadoAnalise
    assert modelos.resolver is resolver
