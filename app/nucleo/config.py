"""Configuração do sistema, lida do `.env` (pydantic-settings).

Os segredos (`JINA_API_KEY`, `ANTHROPIC_API_KEY`) ficam em `SecretStr`: nunca aparecem em `repr`,
logs ou mensagens de erro.
"""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parents[2]  # app/nucleo/config.py -> raiz do projeto
PARTES_CONHECIDAS = ("web", "djen")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=RAIZ / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Partes ligadas (D-055): a CLI e a API só registram os comandos e as rotas destas.
    partes: str = "web,djen"

    # Segredos
    jina_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # IA
    llm_backend: Literal["claude_cli", "anthropic_api"] = "claude_cli"
    # Modelo: o padrão de cada tarefa está em config/modelos.yaml. Estas variáveis sobrescrevem
    # (precedência: --modelo > LLM_MODELO_<TAREFA> > LLM_MODELO > YAML; D-043, D-048).
    llm_modelo: str | None = None
    llm_modelo_relatorio_pagina: str | None = None
    llm_modelo_djen_processo: str | None = None
    llm_max_tokens_entrada: int = 95_000
    llm_max_tokens_saida: int = 4_000
    llm_caracteres_por_token: float = 1.5  # D-038 (a SISTEMA.md sugeria 2.0)
    claude_cli_bin: str = "claude"
    claude_cli_timeout_s: int = 600

    # Jina
    jina_max_tokens_por_pagina: int = 170_000
    jina_cota_total: int = 10_000_000
    jina_limite_total: int = 9_500_000
    jina_max_tokens_por_execucao: int = 200_000
    jina_timeout_http_s: float = 180.0
    jina_x_timeout_s: int = 60
    jina_espera_retry_s: float = 5.0
    cache_jina_ttl_dias: int = 30

    # DJEN (SISTEMA_DJEN.md, seções 5 e 9)
    djen_base_url: str = "https://comunicaapi.pje.jus.br/api/v1"
    djen_contato: str | None = None  # vai no User-Agent só se definido no .env (D-050)
    djen_intervalo_min_s: float = 3.2
    djen_espera_429_s: float = 60.0
    djen_espera_erro_s: float = 5.0
    djen_timeout_s: float = 60.0
    djen_max_paginas: int = 10
    djen_max_dias_intervalo: int = 30
    djen_max_processos_por_consulta: int = 20
    djen_max_tokens_entrada_processo: int = 60_000
    djen_cache_ttl_passado_h: float = 24
    djen_cache_ttl_hoje_min: float = 30

    # Pastas e arquivos
    dir_saidas: Path = Path("saidas")
    dir_dados: Path = Path("data")
    arquivo_precos: Path = Path("config/pricing.yaml")
    arquivo_modelos: Path = Path("config/modelos.yaml")
    dir_prompts: Path = Path("prompts")
    versao_prompt: str = "subagente_juridico_v1"  # reserva; a versão usada vem do modelos.yaml (D-048)

    environment: str = "dev"

    @field_validator("dir_saidas", "dir_dados", "arquivo_precos", "arquivo_modelos", "dir_prompts")
    @classmethod
    def _absoluto(cls, v: Path) -> Path:
        return v if v.is_absolute() else RAIZ / v

    @field_validator("partes")
    @classmethod
    def _partes(cls, v: str) -> str:
        nomes = [x.strip().lower() for x in v.split(",") if x.strip()]
        desconhecidas = [x for x in nomes if x not in PARTES_CONHECIDAS]
        if desconhecidas:
            raise ValueError(f"PARTES desconhecidas: {', '.join(desconhecidas)} (use {', '.join(PARTES_CONHECIDAS)})")
        return ",".join(nomes)

    @property
    def partes_ligadas(self) -> tuple[str, ...]:
        """Partes pedidas em `PARTES` que existem no projeto (um projeto que copiou só o núcleo e o
        DJEN funciona com o padrão, sem a parte web)."""
        raiz = __name__.split(".")[0]
        return tuple(x for x in PARTES_CONHECIDAS
                     if x in self.partes.split(",") and importlib.util.find_spec(f"{raiz}.{x}") is not None)

    @property
    def arquivo_usage_db(self) -> Path:
        return self.dir_dados / "usage.db"

    @property
    def dir_cache_jina(self) -> Path:
        return self.dir_dados / "cache_jina"

    @property
    def dir_cache_djen(self) -> Path:
        return self.dir_dados / "cache_djen"


@lru_cache
def get_settings() -> Settings:
    return Settings()
