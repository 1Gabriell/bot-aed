"""Único lugar do sistema que chama o Jina Reader (SISTEMA.md, seção 6.1).

Toda chamada real: passa pela guarda de orçamento (reserva o pior caso), grava o consumo em
`external_calls` com o contexto do agente atual e salva a resposta no cache local.
A chave nunca aparece em logs, exceções ou arquivos.
"""
from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel

from app.nucleo.config import Settings
from app.nucleo.usage import context
from app.nucleo.usage.pricing import TabelaPrecos, custo_externo
from app.nucleo.usage.store import UsageStore
from app.web.extracao.cache import VARIANTE_PADRAO, VARIANTE_SHADOW, CacheJina, EntradaCache
from app.web.extracao.url import validar_url
from app.web.orcamento import GuardaOrcamentoJina

BASE_URL = "https://r.jina.ai/"
PROVIDER = "jina_reader"


class ErroJina(Exception):
    """A extração falhou (HTTP, rede ou resposta inesperada)."""

    def __init__(self, mensagem: str, *, http_status: int | None = None, tokens_cobrados: int = 0) -> None:
        super().__init__(mensagem)
        self.http_status = http_status
        self.tokens_cobrados = tokens_cobrados


class PaginaJina(BaseModel):
    url: str  # URL normalizada que foi pedida
    url_final: str
    titulo: str | None
    conteudo: str
    aviso: str | None
    tokens: int
    do_cache: bool
    origem_cache: str | None = None  # "jina" | "seed" quando veio do cache
    coletado_em: str
    variante: str
    opcoes: dict[str, Any]
    http_status_site: int | None = None
    chamadas_http: int = 0  # chamadas reais feitas agora (0 se veio do cache)
    tokens_cobrados_agora: int = 0


def agora_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def opcoes_da_variante(settings: Settings, variante: str) -> dict[str, str]:
    """Cabeçalhos de opção (sem o Authorization)."""
    h = {
        "Accept": "application/json",
        "X-Max-Tokens": str(settings.jina_max_tokens_por_pagina),
        "X-Retain-Images": "none",
        "X-Timeout": str(settings.jina_x_timeout_s),
    }
    if variante == VARIANTE_SHADOW:
        h["X-With-Shadow-Dom"] = "true"
        h["X-Engine"] = "browser"
    elif variante != VARIANTE_PADRAO:
        raise ValueError(f"variante desconhecida: {variante}")
    return h


def _tokens(resp: httpx.Response, corpo: dict[str, Any] | None) -> int:
    cab = resp.headers.get("x-usage-tokens")
    if cab and cab.strip().isdigit():
        return int(cab.strip())
    d = (corpo or {}).get("data") or {}
    u = d.get("usage") if isinstance(d, dict) else None
    if isinstance(u, dict) and isinstance(u.get("tokens"), int):
        return u["tokens"]
    m = ((corpo or {}).get("meta") or {}).get("usage") or {}
    return int(m.get("tokens") or 0)


def pagina_de_resposta(
    corpo: dict[str, Any], *, url: str, variante: str, opcoes: dict[str, Any], coletado_em: str,
    do_cache: bool, origem_cache: str | None = None, tokens: int | None = None,
) -> PaginaJina:
    d = corpo.get("data") or {}
    if tokens is None:
        tokens = int(((d.get("usage") or {}).get("tokens")) or 0)
    return PaginaJina(
        url=url,
        url_final=d.get("finalUrl") or d.get("url") or url,
        titulo=d.get("title") or None,
        conteudo=d.get("content") or "",
        aviso=d.get("warning") or None,
        tokens=tokens,
        do_cache=do_cache,
        origem_cache=origem_cache,
        coletado_em=coletado_em,
        variante=variante,
        opcoes=opcoes,
        http_status_site=d.get("httpStatus") or (d.get("metadata") or {}).get("httpStatus"),
    )


class ClienteJina:
    def __init__(
        self,
        settings: Settings,
        store: UsageStore,
        guarda: GuardaOrcamentoJina,
        cache: CacheJina,
        tabela: TabelaPrecos,
    ) -> None:
        self.settings = settings
        self.store = store
        self.guarda = guarda
        self.cache = cache
        self.tabela = tabela

    async def ler(self, url: str, *, variante: str = VARIANTE_PADRAO, usar_cache: bool = True) -> PaginaJina:
        url_n = validar_url(url)
        opcoes = opcoes_da_variante(self.settings, variante)
        if usar_cache:
            e = self.cache.ler(url_n, variante)
            if e is not None:
                return pagina_de_resposta(
                    e.resposta, url=url_n, variante=variante, opcoes=e.opcoes,
                    coletado_em=e.coletado_em, do_cache=True, origem_cache=e.origem, tokens=e.tokens,
                )
        if self.settings.jina_api_key is None or not self.settings.jina_api_key.get_secret_value():
            raise ErroJina("JINA_API_KEY não configurada no .env")

        chamadas = 0
        cobrados = 0
        for tentativa in (1, 2):
            chamadas += 1
            try:
                corpo, status, tokens = await self._chamar(url_n, opcoes)
            except _ErroRepetivel as e:
                cobrados += e.tokens_cobrados
                if tentativa == 1:
                    await asyncio.sleep(self.settings.jina_espera_retry_s)
                    continue
                raise ErroJina(str(e), http_status=e.http_status, tokens_cobrados=cobrados) from None
            except ErroJina as e:
                e.tokens_cobrados += cobrados
                raise
            cobrados += tokens
            coletado = agora_iso()
            self.cache.gravar(
                EntradaCache(
                    url=url, url_normalizada=url_n, variante=variante, coletado_em=coletado,
                    opcoes=opcoes, origem="jina", tokens=tokens, resposta=corpo,
                )
            )
            p = pagina_de_resposta(
                corpo, url=url_n, variante=variante, opcoes=opcoes, coletado_em=coletado,
                do_cache=False, tokens=tokens,
            )
            p.chamadas_http = chamadas
            p.tokens_cobrados_agora = cobrados
            return p
        raise AssertionError("inalcançável")

    async def _chamar(self, url_n: str, opcoes: dict[str, str]) -> tuple[dict[str, Any], int, int]:
        """Uma chamada HTTP, com guarda e registro. Devolve (corpo, status_http, tokens)."""
        assert self.settings.jina_api_key is not None
        cabecalhos = {**opcoes, "Authorization": f"Bearer {self.settings.jina_api_key.get_secret_value()}"}
        with self.guarda.reservar():
            t0 = time.monotonic()
            resp: httpx.Response | None = None
            corpo: dict[str, Any] | None = None
            erro: str | None = None
            try:
                async with httpx.AsyncClient(timeout=self.settings.jina_timeout_http_s) as cli:
                    resp = await cli.get(BASE_URL + url_n, headers=cabecalhos)
                try:
                    j = resp.json()
                    corpo = j if isinstance(j, dict) else None
                except ValueError:
                    corpo = None
            except httpx.HTTPError as e:
                erro = f"falha de rede/timeout ao chamar o Jina: {type(e).__name__}"
            ms = int((time.monotonic() - t0) * 1000)

            tokens = _tokens(resp, corpo) if resp is not None else 0
            http = resp.status_code if resp is not None else None
            d = (corpo or {}).get("data")
            sucesso = http == 200 and isinstance(d, dict) and (corpo or {}).get("code", 200) == 200
            if not sucesso and erro is None:
                detalhe = ""
                if corpo:
                    detalhe = str(corpo.get("readableMessage") or corpo.get("message") or corpo.get("name") or "")[:300]
                erro = f"Jina respondeu HTTP {http}" + (f": {detalhe}" if detalhe else "")
            status = "ok" if sucesso else ("erro_cobrado" if tokens > 0 else "erro")
            conteudo = (d or {}).get("content") if isinstance(d, dict) else None
            self.store.registrar_externo(
                provider=PROVIDER,
                ctx=context.current(),
                target=url_n,
                units=tokens,
                pricing_version=self.tabela.version,
                cost_usd=custo_externo(PROVIDER, tokens, self.tabela),
                status=status,
                http_status=http,
                latency_ms=ms,
                content_chars=len(conteudo) if isinstance(conteudo, str) else None,
                usage={"x_usage_tokens": resp.headers.get("x-usage-tokens") if resp is not None else None,
                       "data_usage": (d or {}).get("usage") if isinstance(d, dict) else None,
                       "opcoes": opcoes, "erro": erro},
            )
            self.guarda.registrar_consumo(tokens)

        if sucesso:
            assert corpo is not None
            return corpo, http or 200, tokens
        if http is not None and (http == 429 or http >= 500):
            raise _ErroRepetivel(erro or "erro", http_status=http, tokens_cobrados=tokens)
        raise ErroJina(erro or "erro", http_status=http, tokens_cobrados=tokens)


class _ErroRepetivel(ErroJina):
    """429 ou 5xx: vale uma nova tentativa."""
