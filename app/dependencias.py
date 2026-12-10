"""Montagem dos objetos padrão (store, guarda, cache, cliente do Jina) a partir das Settings."""
from __future__ import annotations

from app import config
from app.extracao.cache import CacheJina
from app.extracao.jina import ClienteJina
from app.fontes.djen.cache import CacheDJEN
from app.fontes.djen.cliente import ClienteDJEN
from app.usage.budget import GuardaOrcamentoJina, guarda_do_processo
from app.usage.pricing import tabela_padrao
from app.usage.store import UsageStore, store_padrao


def cache_jina() -> CacheJina:
    s = config.get_settings()
    return CacheJina(s.dir_cache_jina, s.cache_jina_ttl_dias)


def guarda() -> GuardaOrcamentoJina:
    return guarda_do_processo(store_padrao(), config.get_settings())


def cliente_jina(store: UsageStore | None = None) -> ClienteJina:
    s = config.get_settings()
    st = store or store_padrao()
    return ClienteJina(s, st, guarda_do_processo(st, s), cache_jina(), tabela_padrao())


def cliente_djen(store: UsageStore | None = None) -> ClienteDJEN:
    s = config.get_settings()
    return ClienteDJEN(s, store or store_padrao(), tabela_padrao(), CacheDJEN(s.dir_cache_djen))
