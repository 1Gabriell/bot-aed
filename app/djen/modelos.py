"""Dados do DJEN já normalizados (SISTEMA_DJEN.md, seção 5.4)."""
from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel


class Parte(BaseModel):
    nome: str
    polo: str | None = None  # 'A' (ativo), 'P' (passivo) ou outro código do tribunal


class Advogado(BaseModel):
    nome: str
    oab: str | None = None
    uf: str | None = None


class Comunicacao(BaseModel):
    id: int
    hash: str | None = None
    data_disponibilizacao: date
    tribunal: str | None = None
    orgao: str | None = None
    tipo_comunicacao: str | None = None
    tipo_documento: str | None = None
    classe: str | None = None
    numero_processo: str  # 20 dígitos
    numero_formatado: str
    meio: str | None = None  # 'D' (Diário) | 'E' (Edital)
    link: str | None = None
    url_certidao: str | None = None
    ativa: bool = True
    motivo_cancelamento: str | None = None
    data_cancelamento: str | None = None
    partes: list[Parte] = []
    advogados: list[Advogado] = []
    texto: str  # limpo (sem HTML), usado na conferência dos trechos
    texto_bruto: str  # como veio da API (evidência)


class ProcessoDJEN(BaseModel):
    numero: str  # 20 dígitos
    numero_formatado: str
    tribunal: str | None = None
    orgao: str | None = None
    classe: str | None = None
    comunicacoes: list[Comunicacao]  # da mais antiga para a mais nova
    partes: list[Parte] = []
    advogados: list[Advogado] = []

    @property
    def ultima(self) -> Comunicacao | None:
        return self.comunicacoes[-1] if self.comunicacoes else None

    @property
    def ultima_data(self) -> date | None:
        return self.comunicacoes[-1].data_disponibilizacao if self.comunicacoes else None

    @property
    def ativas(self) -> list[Comunicacao]:
        return [c for c in self.comunicacoes if c.ativa]

    @property
    def canceladas(self) -> list[Comunicacao]:
        return [c for c in self.comunicacoes if not c.ativa]

    def resumo(self) -> dict[str, Any]:
        u = self.ultima
        return {
            "numero": self.numero_formatado, "tribunal": self.tribunal, "orgao": self.orgao, "classe": self.classe,
            "comunicacoes": len(self.comunicacoes), "canceladas": len(self.canceladas),
            "ultima_data": u.data_disponibilizacao.isoformat() if u else None,
            "ultimo_documento": u.tipo_documento if u else None,
        }
