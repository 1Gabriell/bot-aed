"""Configuração do sistema, lida do `.env` (pydantic-settings).

Os segredos (`JINA_API_KEY`, `ANTHROPIC_API_KEY`) ficam em `SecretStr`: nunca aparecem em `repr`,
logs ou mensagens de erro.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=RAIZ / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Segredos
    jina_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    # IA
    llm_backend: Literal["claude_cli", "anthropic_api"] = "claude_cli"
    # Modelo: o padrão de cada tarefa está em config/modelos.yaml. Estas variáveis sobrescrevem
    # (precedência: --modelo > LLM_MODELO_<TAREFA> > LLM_MODELO > YAML; D-043, D-048).
    llm_modelo: str | None = None
    llm_modelo_relatorio_pagina: str | None = None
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

    @property
    def arquivo_usage_db(self) -> Path:
        return self.dir_dados / "usage.db"

    @property
    def dir_cache_jina(self) -> Path:
        return self.dir_dados / "cache_jina"


@lru_cache
def get_settings() -> Settings:
    return Settings()
