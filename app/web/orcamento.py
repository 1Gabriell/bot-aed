"""Guarda de orçamento do Jina (SISTEMA.md, seção 5).

Verificada antes de cada chamada real. Reserva o pior caso (`JINA_MAX_TOKENS_POR_PAGINA`) e
considera também as reservas de chamadas em andamento no mesmo processo, para que chamadas em
paralelo (API) não ultrapassem o limite juntas.
"""
from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from app.nucleo.config import Settings
from app.nucleo.usage.store import UsageStore


class OrcamentoJinaEsgotado(Exception):
    """A chamada ao Jina foi recusada pela guarda de orçamento."""


@dataclass(frozen=True)
class SituacaoOrcamento:
    cota_total: int
    limite_total: int
    consumido_total: int
    consumido_execucao: int
    max_por_execucao: int
    reserva_por_pagina: int

    @property
    def restante_cota(self) -> int:
        return self.cota_total - self.consumido_total

    @property
    def disponivel_ate_limite(self) -> int:
        return max(0, self.limite_total - self.consumido_total)

    @property
    def disponivel_execucao(self) -> int:
        return max(0, self.max_por_execucao - self.consumido_execucao)


class GuardaOrcamentoJina:
    def __init__(self, store: UsageStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        self.consumido_execucao = 0
        self._reservado = 0
        self._lock = threading.Lock()

    @property
    def reserva(self) -> int:
        return self.settings.jina_max_tokens_por_pagina

    def situacao(self) -> SituacaoOrcamento:
        s = self.settings
        return SituacaoOrcamento(
            cota_total=s.jina_cota_total,
            limite_total=s.jina_limite_total,
            consumido_total=self.store.jina_consumido_total(),
            consumido_execucao=self.consumido_execucao,
            max_por_execucao=s.jina_max_tokens_por_execucao,
            reserva_por_pagina=self.reserva,
        )

    def _checar(self, consumido_total: int) -> None:
        s = self.settings
        pior_caso = self._reservado + self.reserva
        if consumido_total + pior_caso > s.jina_limite_total:
            raise OrcamentoJinaEsgotado(
                f"limite total do Jina: consumido {consumido_total:,} + reserva {pior_caso:,} "
                f"> limite {s.jina_limite_total:,} tokens"
            )
        if self.consumido_execucao + pior_caso > s.jina_max_tokens_por_execucao:
            raise OrcamentoJinaEsgotado(
                f"limite por execução do Jina: consumido nesta execução {self.consumido_execucao:,} "
                f"+ reserva {pior_caso:,} > {s.jina_max_tokens_por_execucao:,} tokens"
            )

    def verificar(self) -> None:
        """Levanta `OrcamentoJinaEsgotado` se uma nova chamada não couber no orçamento."""
        with self._lock:
            self._checar(self.store.jina_consumido_total())

    @contextmanager
    def reservar(self) -> Iterator[None]:
        """Reserva o pior caso durante a chamada. Quem chama deve gravar o consumo
        (`store.registrar_externo` e `registrar_consumo`) antes de sair do bloco."""
        with self._lock:
            self._checar(self.store.jina_consumido_total())
            self._reservado += self.reserva
        try:
            yield
        finally:
            with self._lock:
                self._reservado -= self.reserva

    def registrar_consumo(self, unidades: int) -> None:
        with self._lock:
            self.consumido_execucao += unidades


_guarda: GuardaOrcamentoJina | None = None


def guarda_do_processo(store: UsageStore, settings: Settings) -> GuardaOrcamentoJina:
    """Uma guarda por processo: o limite por execução vale para o processo inteiro."""
    global _guarda
    if _guarda is None or _guarda.store.path != store.path:
        _guarda = GuardaOrcamentoJina(store, settings)
    return _guarda
