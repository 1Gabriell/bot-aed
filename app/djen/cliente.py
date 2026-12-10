"""Único lugar do sistema que chama a API do DJEN (SISTEMA_DJEN.md, seção 5.3).

- Ritmo: intervalo mínimo entre requisições (`DJEN_INTERVALO_MIN_S`), compartilhado no processo;
  se `x-ratelimit-remaining <= 2`, espera completar 60 s desde a requisição mais antiga da janela.
- 429: espera `DJEN_ESPERA_429_S` e tenta 1 vez; se repetir, `LimiteDJEN`. 5xx/timeout: 1 nova
  tentativa após `DJEN_ESPERA_ERRO_S`.
- Paginação com `itensPorPagina=100` até `count`, página vazia ou `DJEN_MAX_PAGINAS`.
- Cache em `data/cache_djen/` (24 h para consultas passadas, 30 min se inclui hoje).
- Cada requisição HTTP vira uma linha em `external_calls` (`provider='djen'`, custo 0), com
  `target` = tipo + hash da consulta: nunca OAB ou nome de parte.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from app import VERSAO
from app.djen.cache import CacheDJEN
from app.djen.consulta import ConsultaDJEN
from app.nucleo.config import Settings
from app.nucleo.usage import context
from app.nucleo.usage.pricing import TabelaPrecos, custo_externo
from app.nucleo.usage.store import UsageStore

PROVIDER = "djen"
TETO_API = 10_000
JANELA_S = 60.0
LIMIAR_RESTANTE = 2


class ErroDJEN(Exception):
    """Falha ao consultar o DJEN (rede, 4xx/5xx, resposta inesperada)."""


class LimiteDJEN(ErroDJEN):
    """O DJEN recusou por limite de requisições (429) duas vezes seguidas."""


class Relogio(Protocol):
    def agora(self) -> float: ...

    async def dormir(self, segundos: float) -> None: ...


class RelogioReal:
    def agora(self) -> float:
        return time.monotonic()

    async def dormir(self, segundos: float) -> None:
        await asyncio.sleep(segundos)


class Ritmo:
    """Controle de ritmo compartilhado (um por processo; D-050)."""

    def __init__(self, intervalo_min_s: float) -> None:
        self.intervalo_min_s = intervalo_min_s
        self.ultimo: float | None = None
        self.recentes: deque[float] = deque()
        self.restante: int | None = None
        self.limite: int | None = None
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _lock_do_loop(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._lock, self._loop = asyncio.Lock(), loop
        return self._lock

    async def aguardar_vez(self, relogio: Relogio) -> float:
        """Espera o necessário e marca o envio. Devolve quanto esperou (segundos)."""
        async with self._lock_do_loop():
            agora = relogio.agora()
            while self.recentes and agora - self.recentes[0] >= JANELA_S:
                self.recentes.popleft()
            espera = 0.0
            if self.ultimo is not None:
                espera = max(espera, self.ultimo + self.intervalo_min_s - agora)
            if self.restante is not None and self.restante <= LIMIAR_RESTANTE and self.recentes:
                espera = max(espera, self.recentes[0] + JANELA_S - agora)
                self.restante = None  # a janela se completa durante a espera
            if espera > 0:
                await relogio.dormir(espera)
            self.ultimo = relogio.agora()
            self.recentes.append(self.ultimo)
            return max(espera, 0.0)

    def atualizar(self, headers: httpx.Headers) -> None:
        for nome, attr in (("x-ratelimit-remaining", "restante"), ("x-ratelimit-limit", "limite")):
            v = headers.get(nome)
            if v is not None and v.strip().lstrip("-").isdigit():
                setattr(self, attr, int(v))


_ritmo_processo: Ritmo | None = None


def ritmo_do_processo(intervalo_min_s: float) -> Ritmo:
    global _ritmo_processo
    if _ritmo_processo is None or _ritmo_processo.intervalo_min_s != intervalo_min_s:
        _ritmo_processo = Ritmo(intervalo_min_s)
    return _ritmo_processo


class RespostaHTTP(BaseModel):
    status: int
    dados: Any = None
    headers: dict[str, str] = {}
    latencia_ms: int = 0


class ResultadoConsultaDJEN(BaseModel):
    consulta: ConsultaDJEN
    itens_brutos: list[dict[str, Any]]
    count: int
    paginas: int
    requisicoes: int  # requisições HTTP feitas agora (0 se veio do cache), com novas tentativas
    truncado: bool
    do_cache: bool
    coletado_em: str  # ISO 8601 UTC
    avisos: list[str] = []


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds").replace("+00:00", "Z")


class ClienteDJEN:
    def __init__(
        self,
        settings: Settings,
        store: UsageStore,
        tabela: TabelaPrecos,
        cache: CacheDJEN,
        *,
        relogio: Relogio | None = None,
        ritmo: Ritmo | None = None,
    ) -> None:
        self.s = settings
        self.store = store
        self.tabela = tabela
        self.cache = cache
        self.relogio = relogio or RelogioReal()
        self.ritmo = ritmo or ritmo_do_processo(settings.djen_intervalo_min_s)
        self.requisicoes = 0  # total feito por este cliente (para os orçamentos das Fases 7 e 9)

    @property
    def user_agent(self) -> str:
        contato = (self.s.djen_contato or "").strip()
        return f"bot-aed/{VERSAO}" + (f" (+{contato})" if contato else "")

    def _registrar(self, alvo: str, status: str, http_status: int | None, ms: int, chars: int | None,
                   extra: dict[str, Any]) -> None:
        self.store.registrar_externo(
            provider=PROVIDER, ctx=context.current(), target=alvo, units=1,
            pricing_version=self.tabela.version, cost_usd=custo_externo(PROVIDER, 1, self.tabela),
            status=status, http_status=http_status, latency_ms=ms, content_chars=chars, usage=extra,
        )

    async def _uma(self, cli: httpx.AsyncClient, caminho: str, params: dict[str, str], alvo: str) -> RespostaHTTP:
        await self.ritmo.aguardar_vez(self.relogio)
        self.requisicoes += 1
        t0 = time.monotonic()
        extra: dict[str, Any] = {"pagina": params.get("pagina")}
        try:
            r = await cli.get(caminho, params=params)
        except httpx.HTTPError as e:
            ms = int((time.monotonic() - t0) * 1000)
            self._registrar(alvo, "erro", None, ms, None, {**extra, "erro": type(e).__name__})
            return RespostaHTTP(status=0, dados={"erro": f"{type(e).__name__}"}, latencia_ms=ms)
        ms = int((time.monotonic() - t0) * 1000)
        self.ritmo.atualizar(r.headers)
        extra["ratelimit_remaining"] = r.headers.get("x-ratelimit-remaining")
        extra["ratelimit_limit"] = r.headers.get("x-ratelimit-limit")
        try:
            dados = r.json()
        except ValueError:
            dados = None
        if isinstance(dados, dict) and isinstance(dados.get("items"), list):
            extra["itens"] = len(dados["items"])
        status = "ok" if r.status_code < 400 else ("limite" if r.status_code == 429 else "erro")
        self._registrar(alvo, status, r.status_code, ms, len(r.content), extra)
        cab = {k: v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit")}
        return RespostaHTTP(status=r.status_code, dados=dados, headers=cab, latencia_ms=ms)

    async def requisitar(self, caminho: str, params: dict[str, str], alvo: str,
                         cli: httpx.AsyncClient | None = None) -> RespostaHTTP:
        """GET com ritmo, registro e no máximo 1 nova tentativa (429 ou 5xx/timeout).
        Devolve a resposta (inclusive 4xx); levanta `LimiteDJEN` ou `ErroDJEN` se esgotar."""
        if cli is None:
            async with self._http() as novo:
                return await self.requisitar(caminho, params, alvo, novo)
        r = await self._uma(cli, caminho, params, alvo)
        if r.status == 429:
            await self.relogio.dormir(self.s.djen_espera_429_s)
            r = await self._uma(cli, caminho, params, alvo)
            if r.status == 429:
                raise LimiteDJEN("o DJEN recusou por limite de requisições duas vezes seguidas; "
                                 "tente de novo em alguns minutos")
        elif r.status == 0 or r.status >= 500:
            await self.relogio.dormir(self.s.djen_espera_erro_s)
            r = await self._uma(cli, caminho, params, alvo)
        if r.status == 429:
            raise LimiteDJEN("o DJEN recusou por limite de requisições")
        if r.status == 0 or r.status >= 500:
            raise ErroDJEN(f"o DJEN não respondeu (HTTP {r.status or 'sem resposta'}: {_mensagem(r.dados)})")
        return r

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.s.djen_base_url.rstrip("/"), timeout=self.s.djen_timeout_s,
                                 headers={"User-Agent": self.user_agent, "Accept": "application/json"})

    async def buscar(self, consulta: ConsultaDJEN, *, sem_cache: bool = False) -> ResultadoConsultaDJEN:
        chave = consulta.chave()
        validade = (timedelta(minutes=self.s.djen_cache_ttl_hoje_min) if consulta.inclui_hoje()
                    else timedelta(hours=self.s.djen_cache_ttl_passado_h))
        if not sem_cache:
            c = self.cache.ler(chave, validade)
            if c is not None:
                return ResultadoConsultaDJEN(consulta=consulta, itens_brutos=c["itens_brutos"], count=c["count"],
                                             paginas=c["paginas"], requisicoes=0, truncado=c["truncado"],
                                             do_cache=True, coletado_em=c["coletado_em"], avisos=c.get("avisos", []))
        params = consulta.parametros()
        alvo = consulta.alvo_registro()
        itens: list[dict[str, Any]] = []
        count: int | None = None
        paginas = 0
        antes = self.requisicoes
        avisos: list[str] = []
        parou_no_teto = False
        async with self._http() as cli:
            pagina = 1
            while True:
                if pagina > self.s.djen_max_paginas:
                    parou_no_teto = True
                    break
                r = await self.requisitar("/comunicacao", {**params, "pagina": str(pagina)}, alvo, cli)
                if r.status >= 400:
                    raise ErroDJEN(f"o DJEN recusou a consulta (HTTP {r.status}: {_mensagem(r.dados)})")
                if not isinstance(r.dados, dict) or not isinstance(r.dados.get("items"), list):
                    raise ErroDJEN(f"resposta inesperada do DJEN: {_mensagem(r.dados)}")
                paginas += 1
                if count is None:
                    count = int(r.dados.get("count") or 0)
                lote = r.dados["items"]
                if not lote:
                    break
                itens.extend(lote)
                if len(itens) >= count:
                    break
                pagina += 1
        count = count or 0
        truncado = parou_no_teto and count > len(itens)
        if truncado:
            avisos.append(f"resultado truncado: a API informou {count} comunicações e foram trazidas {len(itens)} "
                          f"(limite de {self.s.djen_max_paginas} páginas, DJEN_MAX_PAGINAS)")
        elif count > len(itens):
            avisos.append(f"a API informou {count} comunicações mas devolveu {len(itens)}")
        if count >= TETO_API:
            avisos.append(f"a API para em {TETO_API:,} resultados".replace(",", ".") +
                          ": refine a consulta (intervalo menor, tribunal, meio)")
        agora = _iso(datetime.now(UTC))
        self.cache.gravar(chave, {"consulta": consulta.model_dump(mode="json"), "coletado_em": agora, "count": count,
                                  "paginas": paginas, "itens_brutos": itens, "truncado": truncado, "avisos": avisos})
        return ResultadoConsultaDJEN(consulta=consulta, itens_brutos=itens, count=count, paginas=paginas,
                                     requisicoes=self.requisicoes - antes, truncado=truncado, do_cache=False,
                                     coletado_em=agora, avisos=avisos)

    async def tribunais(self, *, sem_cache: bool = False) -> tuple[list[dict[str, Any]], bool]:
        """`/comunicacao/tribunal` (dado institucional). Devolve (lista, do_cache). Cache de 24 h."""
        chave = "tribunais"
        if not sem_cache:
            c = self.cache.ler(chave, timedelta(hours=self.s.djen_cache_ttl_passado_h))
            if c is not None:
                return c["dados"], True
        r = await self.requisitar("/comunicacao/tribunal", {}, "djen:tribunais")
        if r.status >= 400 or not isinstance(r.dados, list):
            raise ErroDJEN(f"resposta inesperada do DJEN em /comunicacao/tribunal (HTTP {r.status})")
        self.cache.gravar(chave, {"coletado_em": _iso(datetime.now(UTC)), "dados": r.dados})
        return r.dados, False


def _mensagem(dados: Any) -> str:
    if isinstance(dados, dict):
        return str(dados.get("message") or dados.get("erro") or dados.get("status") or "")[:300]
    return str(dados)[:300] if dados is not None else ""


__all__ = ["ClienteDJEN", "ErroDJEN", "LimiteDJEN", "Relogio", "RelogioReal", "RespostaHTTP",
           "ResultadoConsultaDJEN", "Ritmo", "ritmo_do_processo"]
