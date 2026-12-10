"""Escolha do modelo de IA por tarefa (SISTEMA_DJEN.md, seção 4.1; D-043, D-048).

Nenhum fluxo ou tarefa cita um modelo pelo nome: todos chamam `resolver(tarefa, escolha)`.
Precedência: `escolha` (--modelo do CLI/API) > `LLM_MODELO_<TAREFA>` > `LLM_MODELO` >
`tarefas.<tarefa>.modelo` em `config/modelos.yaml`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from app.nucleo import config
from app.nucleo.config import Settings
from app.nucleo.usage.pricing import ModeloDesconhecido, TabelaPrecos, tabela_padrao


class ErroConfigModelos(ValueError):
    """`config/modelos.yaml` inconsistente: tarefa ausente, provedor sem backend etc."""


@dataclass(frozen=True)
class ModeloResolvido:
    apelido: str | None  # None quando o modelo pedido não tem apelido no YAML
    provedor: str
    modelo: str  # identificador canônico (o que está no pricing.yaml)
    backend: str
    max_tokens_saida: int | None
    versao_prompt: str | None


@dataclass(frozen=True)
class ConfigModelos:
    modelos: dict[str, dict[str, str]]  # apelido -> {provedor, modelo}
    tarefas: dict[str, dict[str, Any]]
    provedores: dict[str, list[str]]  # provedor -> backends que o atendem

    def tarefa(self, nome: str) -> dict[str, Any]:
        if nome not in self.tarefas:
            raise ErroConfigModelos(f"tarefa de IA sem configuração em modelos.yaml: {nome!r}")
        return self.tarefas[nome]


def carregar_config(path: Path) -> ConfigModelos:
    bruto = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    modelos = {a: {"provedor": str(m["provedor"]), "modelo": str(m["modelo"])} for a, m in (bruto.get("modelos") or {}).items()}
    provedores = {p: list((v or {}).get("backends") or []) for p, v in (bruto.get("provedores") or {}).items()}
    return ConfigModelos(modelos=modelos, tarefas=dict(bruto.get("tarefas") or {}), provedores=provedores)


def config_padrao() -> ConfigModelos:
    return carregar_config(config.get_settings().arquivo_modelos)


def escolha_da_tarefa(tarefa: str, escolha: str | None, settings: Settings, cfg: ConfigModelos) -> str:
    """Aplica a precedência e devolve o apelido ou identificador escolhido (ainda não resolvido)."""
    if escolha:
        return escolha
    por_tarefa = getattr(settings, f"llm_modelo_{tarefa}", None) or os.environ.get(f"LLM_MODELO_{tarefa.upper()}")
    if por_tarefa:
        return por_tarefa
    if settings.llm_modelo:
        return settings.llm_modelo
    padrao = cfg.tarefa(tarefa).get("modelo")
    if not padrao:
        raise ErroConfigModelos(f"tarefa {tarefa!r} sem 'modelo' em modelos.yaml")
    return str(padrao)


def resolver(
    tarefa: str,
    escolha: str | None = None,
    *,
    backend: str | None = None,
    settings: Settings | None = None,
    tabela: TabelaPrecos | None = None,
    cfg: ConfigModelos | None = None,
) -> ModeloResolvido:
    """Resolve o modelo de uma tarefa. Levanta `ModeloDesconhecido` (apelido desconhecido ou modelo
    sem preço) ou `ErroConfigModelos` (tarefa/provedor/backend inconsistentes)."""
    s = settings or config.get_settings()
    tab = tabela or tabela_padrao()
    c = cfg or config_padrao()
    t = c.tarefa(tarefa)
    pedido = escolha_da_tarefa(tarefa, escolha, s, c)

    if pedido in c.modelos:
        apelido: str | None = pedido
        canonico = c.modelos[pedido]["modelo"]
        tab.resolver_modelo(canonico)  # garante que tem preço
    else:
        canonico = tab.resolver_modelo(pedido)  # id completo ou com sufixo de data; sem preço -> erro
        apelido = next((a for a, m in c.modelos.items() if m["modelo"] == canonico), None)
        if apelido is None:
            raise ModeloDesconhecido(f"modelo {pedido!r} sem entrada em modelos.yaml (provedor desconhecido)")
    provedor = c.modelos[apelido]["provedor"]

    nome_backend = backend or s.llm_backend
    if provedor not in c.provedores:
        raise ErroConfigModelos(f"provedor {provedor!r} sem backends em modelos.yaml")
    if nome_backend not in c.provedores[provedor]:
        raise ErroConfigModelos(
            f"o backend {nome_backend!r} não atende o provedor {provedor!r} "
            f"(disponíveis: {', '.join(c.provedores[provedor]) or 'nenhum'})"
        )
    mts = t.get("max_tokens_saida")
    return ModeloResolvido(
        apelido=apelido, provedor=provedor, modelo=canonico, backend=nome_backend,
        max_tokens_saida=int(mts) if mts else None, versao_prompt=t.get("versao_prompt"),
    )


__all__ = ["ConfigModelos", "ErroConfigModelos", "ModeloDesconhecido", "ModeloResolvido", "carregar_config",
           "config_padrao", "escolha_da_tarefa", "resolver"]
