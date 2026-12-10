"""Cálculo de custo a partir do objeto `usage` (MEDICAO_DE_CUSTOS.md, seção 4).

Os valores usam `Decimal` para o recálculo bater centavo a centavo com o `total_cost_usd`
informado pelo Claude Code. Modelo desconhecido gera erro: nunca assumimos um preço.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import yaml

MILHAO = Decimal(1_000_000)


class ModeloDesconhecido(KeyError):
    """O modelo não está em `config/pricing.yaml`."""


@dataclass(frozen=True)
class Faixa:
    max_prompt_tokens: int | None
    input: Decimal
    output: Decimal
    cache_write_5m: Decimal
    cache_write_1h: Decimal
    cache_read: Decimal


@dataclass(frozen=True)
class TabelaPrecos:
    version: str
    modelos: dict[str, tuple[Faixa, ...]]
    aliases: dict[str, str]
    multiplicador_geo_us: Decimal
    externos: dict[str, Decimal]  # provider -> USD por milhão de unidades

    def resolver_modelo(self, modelo: str) -> str:
        """Aceita o nome canônico, um apelido (haiku) ou um nome com sufixo de data."""
        if modelo in self.modelos:
            return modelo
        if modelo in self.aliases:
            return self.aliases[modelo]
        candidatos = [m for m in self.modelos if modelo.startswith(m)]
        if candidatos:
            return max(candidatos, key=len)
        raise ModeloDesconhecido(f"modelo sem preço em pricing.yaml: {modelo!r}")

    def faixa(self, modelo: str, prompt_tokens: int) -> Faixa:
        for f in self.modelos[self.resolver_modelo(modelo)]:
            if f.max_prompt_tokens is None or prompt_tokens <= f.max_prompt_tokens:
                return f
        raise ModeloDesconhecido(f"nenhuma faixa de preço para {modelo} com {prompt_tokens} tokens")


def _d(v: Any) -> Decimal:
    return Decimal(str(v))


def _apelidos_de_modelos_yaml(arquivo: Path) -> dict[str, str]:
    """Apelidos (`haiku` -> `claude-haiku-5-5`) lidos do `modelos.yaml` (D-048)."""
    if not arquivo.is_file():
        return {}
    bruto = yaml.safe_load(arquivo.read_text(encoding="utf-8")) or {}
    return {apelido: str(m["modelo"]) for apelido, m in (bruto.get("modelos") or {}).items()}


def carregar_tabela(path: Path, arquivo_modelos: Path | None = None) -> TabelaPrecos:
    """Lê o `pricing.yaml`. Os apelidos vêm do próprio arquivo (formato antigo) ou do
    `modelos.yaml` (por padrão, o da mesma pasta)."""
    bruto = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    aliases = dict(bruto.get("aliases") or {})
    if not aliases:
        aliases = _apelidos_de_modelos_yaml(Path(arquivo_modelos or Path(path).parent / "modelos.yaml"))
    modelos = {
        nome: tuple(
            Faixa(
                max_prompt_tokens=t.get("max_prompt_tokens"),
                input=_d(t["input"]),
                output=_d(t["output"]),
                cache_write_5m=_d(t["cache_write_5m"]),
                cache_write_1h=_d(t["cache_write_1h"]),
                cache_read=_d(t["cache_read"]),
            )
            for t in m["tiers"]
        )
        for nome, m in bruto["models"].items()
    }
    return TabelaPrecos(
        version=str(bruto["version"]),
        modelos=modelos,
        aliases=aliases,
        multiplicador_geo_us=_d((bruto.get("multipliers") or {}).get("inference_geo_us", 1)),
        externos={k: _d(v["usd_per_million"]) for k, v in (bruto.get("external") or {}).items()},
    )


@lru_cache
def tabela_padrao() -> TabelaPrecos:
    from app.nucleo import config

    s = config.get_settings()
    return carregar_tabela(s.arquivo_precos, s.arquivo_modelos)


@dataclass(frozen=True)
class TokensUso:
    """Tokens de uma resposta, já separados pelas categorias de preço."""

    input: int = 0
    output: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0
    cache_read: int = 0
    web_search_requests: int = 0
    inference_geo: str | None = None
    service_tier: str | None = None

    @property
    def prompt(self) -> int:
        """Tamanho do prompt, usado para escolher a faixa (soma entrada + cache)."""
        return self.input + self.cache_write_5m + self.cache_write_1h + self.cache_read

    @classmethod
    def de_usage(cls, usage: Mapping[str, Any]) -> "TokensUso":
        """Lê o `usage` da Messages API (ou do `claude -p --output-format json`).

        Usa o detalhamento `cache_creation.ephemeral_*`. Se ele não vier, todo o
        `cache_creation_input_tokens` é tratado como cache de 5 min (TTL padrão da API).
        """
        cc = usage.get("cache_creation") or {}
        total_criacao = int(usage.get("cache_creation_input_tokens") or 0)
        if cc:
            w5 = int(cc.get("ephemeral_5m_input_tokens") or 0)
            w1 = int(cc.get("ephemeral_1h_input_tokens") or 0)
        else:
            w5, w1 = total_criacao, 0
        stu = usage.get("server_tool_use") or {}
        return cls(
            input=int(usage.get("input_tokens") or 0),
            output=int(usage.get("output_tokens") or 0),
            cache_write_5m=w5,
            cache_write_1h=w1,
            cache_read=int(usage.get("cache_read_input_tokens") or 0),
            web_search_requests=int(stu.get("web_search_requests") or 0),
            inference_geo=usage.get("inference_geo"),
            service_tier=usage.get("service_tier"),
        )


def custo_llm(modelo: str, usage: Mapping[str, Any] | TokensUso, tabela: TabelaPrecos | None = None) -> Decimal:
    """Custo em USD de uma resposta, pela fórmula da seção 4 (faixa pelo tamanho do prompt)."""
    tabela = tabela or tabela_padrao()
    t = usage if isinstance(usage, TokensUso) else TokensUso.de_usage(usage)
    f = tabela.faixa(modelo, t.prompt)
    custo = (
        t.input * f.input
        + t.output * f.output
        + t.cache_write_5m * f.cache_write_5m
        + t.cache_write_1h * f.cache_write_1h
        + t.cache_read * f.cache_read
    ) / MILHAO
    if t.inference_geo == "us":
        custo *= tabela.multiplicador_geo_us
    return custo


def custo_llm_sem_cache(modelo: str, usage: Mapping[str, Any] | TokensUso, tabela: TabelaPrecos | None = None) -> Decimal:
    """Custo se todo o prompt fosse cobrado como entrada normal (sem prompt caching).

    É o que a API cobraria por uma página única, analisada uma vez (MEDICAO_DE_CUSTOS.md, seção 6).
    """
    tabela = tabela or tabela_padrao()
    t = usage if isinstance(usage, TokensUso) else TokensUso.de_usage(usage)
    f = tabela.faixa(modelo, t.prompt)
    custo = (t.prompt * f.input + t.output * f.output) / MILHAO
    if t.inference_geo == "us":
        custo *= tabela.multiplicador_geo_us
    return custo


def custo_externo(provider: str, unidades: int, tabela: TabelaPrecos | None = None) -> Decimal:
    tabela = tabela or tabela_padrao()
    if provider not in tabela.externos:
        raise KeyError(f"serviço externo sem preço em pricing.yaml: {provider!r}")
    return Decimal(unidades) * tabela.externos[provider] / MILHAO
