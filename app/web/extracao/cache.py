"""Cache local das respostas do Jina (SISTEMA.md, seção 6.2).

Arquivo: `data/cache_jina/<sha256>.json`. Para a variante padrão, o hash é o da URL
normalizada. A variante com shadow DOM + browser usa outra chave (DECISOES.md D-023).
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.web.extracao.url import normalizar_url, sha256_url

VARIANTE_PADRAO = "padrao"
VARIANTE_SHADOW = "shadow_dom_browser"


class EntradaCache(BaseModel):
    url: str
    url_normalizada: str
    variante: str
    coletado_em: str  # ISO 8601 UTC
    opcoes: dict[str, Any]
    origem: str  # "jina" | "seed"
    fixo: bool = False  # entradas da semente não expiram (D-023)
    tokens: int | None = None
    resposta: dict[str, Any]


def chave_cache(url: str, variante: str = VARIANTE_PADRAO) -> str:
    base = normalizar_url(url)
    if variante != VARIANTE_PADRAO:
        base = f"{base}#variante={variante}"
    return sha256_url(base)


def _data(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


class CacheJina:
    def __init__(self, pasta: Path, ttl_dias: int) -> None:
        self.pasta = Path(pasta)
        self.ttl = timedelta(days=ttl_dias)

    def caminho(self, url: str, variante: str = VARIANTE_PADRAO) -> Path:
        return self.pasta / f"{chave_cache(url, variante)}.json"

    def ler(self, url: str, variante: str = VARIANTE_PADRAO, agora: datetime | None = None) -> EntradaCache | None:
        p = self.caminho(url, variante)
        if not p.exists():
            return None
        try:
            e = EntradaCache.model_validate_json(p.read_text(encoding="utf-8"))
        except ValueError:
            return None  # arquivo corrompido: tratado como ausente
        if not e.fixo and (agora or datetime.now(UTC)) - _data(e.coletado_em) > self.ttl:
            return None
        return e

    def gravar(self, entrada: EntradaCache) -> Path:
        self.pasta.mkdir(parents=True, exist_ok=True)
        p = self.caminho(entrada.url_normalizada, entrada.variante)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(entrada.model_dump(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        return p
