"""Contrato de uma tarefa de IA (SISTEMA_DJEN.md, seção 4.3).

Uma tarefa define o formato da resposta (`schema`), como montar a mensagem a partir da entrada e
como conferir a resposta contra a origem. O motor (`app/nucleo/ia/motor.py`) faz o resto: chamada,
validação, nova tentativa e custos. Tarefa nova não mexe no motor nem nas outras tarefas.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

E = TypeVar("E", contravariant=True)
R = TypeVar("R", bound=BaseModel)  # invariante: aparece em atributo e em parâmetro


@dataclass(frozen=True)
class Preparacao:
    """O que foi enviado à IA: o texto de origem usado na conferência e se houve corte."""

    texto_fonte: str
    parcial: bool = False
    pct_analisado: float = 100.0
    detalhes: dict[str, Any] = field(default_factory=dict)  # específico da tarefa (ex.: omitidas)


@dataclass
class Verificacao:
    """Resultado da conferência antialucinação: falhas por tipo (ex.: {'trecho': 2})."""

    falhas: dict[str, int] = field(default_factory=dict)

    @property
    def total_falhas(self) -> int:
        return sum(self.falhas.values())

    def somar(self, tipo: str, n: int = 1) -> None:
        self.falhas[tipo] = self.falhas.get(tipo, 0) + n


class TarefaIA(Protocol[E, R]):
    nome: str  # 'relatorio_pagina', 'djen_processo'
    schema: type[R]
    instrucao_final: str  # última linha da mensagem (vai como argumento do `claude -p`)

    def montar_mensagem(self, entrada: E) -> tuple[str, Preparacao]: ...

    def verificar(self, resposta: R, entrada: E, preparacao: Preparacao) -> Verificacao: ...


__all__ = ["Preparacao", "TarefaIA", "Verificacao"]
