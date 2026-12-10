"""Montagem do cliente padrão do DJEN a partir das Settings."""
from __future__ import annotations

from app.djen.cache import CacheDJEN
from app.djen.cliente import ClienteDJEN
from app.nucleo import config
from app.nucleo.usage.pricing import tabela_padrao
from app.nucleo.usage.store import UsageStore, store_padrao


def cliente_djen(store: UsageStore | None = None) -> ClienteDJEN:
    s = config.get_settings()
    return ClienteDJEN(s, store or store_padrao(), tabela_padrao(), CacheDJEN(s.dir_cache_djen))
