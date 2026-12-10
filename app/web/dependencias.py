"""Montagem dos objetos padrão da parte web (cache e cliente do Jina, guarda da cota) a partir das Settings."""
from __future__ import annotations

from app.nucleo import config
from app.nucleo.usage.pricing import tabela_padrao
from app.nucleo.usage.store import UsageStore, store_padrao
from app.web.extracao.cache import CacheJina
from app.web.extracao.jina import ClienteJina
from app.web.orcamento import GuardaOrcamentoJina, guarda_do_processo


def cache_jina() -> CacheJina:
    s = config.get_settings()
    return CacheJina(s.dir_cache_jina, s.cache_jina_ttl_dias)


def guarda() -> GuardaOrcamentoJina:
    return guarda_do_processo(store_padrao(), config.get_settings())


def cliente_jina(store: UsageStore | None = None) -> ClienteJina:
    s = config.get_settings()
    st = store or store_padrao()
    return ClienteJina(s, st, guarda_do_processo(st, s), cache_jina(), tabela_padrao())
