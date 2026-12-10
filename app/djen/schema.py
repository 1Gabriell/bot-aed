"""Formato da resposta da tarefa `djen_processo` (SISTEMA_DJEN.md, seção 6.2).

Tolerante a pequenas variações (maiúsculas, acentos, listas vazias como null). Os campos
`*_verificado` não vêm da IA: são preenchidos pela conferência (seção 6.3).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.nucleo.ia.schema_base import _Base, _enum, _enum_ou_outro, _lista_de_texto

Ato = Literal["despacho", "decisao_interlocutoria", "sentenca", "acordao", "intimacao_generica", "citacao", "edital",
              "audiencia", "outro"]
ATOS: tuple[str, ...] = Ato.__args__  # type: ignore[attr-defined]
Nivel = Literal["indicio", "relevante"]
MAX_COMUNICACOES = 15
MAX_PONTOS = 6


class ProcessoInfo(_Base):
    numero: str
    tribunal: str | None = None
    orgao: str | None = None
    classe: str | None = None


class UltimoAto(_Base):
    id: int
    data: str
    descricao: str
    verificado: bool | None = None
    data_publicacao: str | None = None  # preenchida pela conferência, a partir da fonte


class Prazo(_Base):
    quantidade: float
    unidade: Literal["dias", "horas", "meses"]
    tipo: Literal["uteis", "corridos"] | None = None

    @field_validator("unidade", mode="before")
    @classmethod
    def _unidade(cls, v: Any) -> Any:
        s = _enum(v)
        return {"dia": "dias", "hora": "horas", "mes": "meses", "meses": "meses"}.get(s, s)

    @field_validator("tipo", mode="before")
    @classmethod
    def _tipo(cls, v: Any) -> Any:
        s = _enum(v)
        if s in (None, "", "null", "nao_informado"):
            return None
        return {"util": "uteis", "dias_uteis": "uteis", "corrido": "corridos", "dias_corridos": "corridos"}.get(s, s)

    @property
    def quantidade_texto(self) -> str:
        q = self.quantidade
        return str(int(q)) if float(q).is_integer() else str(q).replace(".", ",")


class PrazoLegalSugerido(_Base):
    descricao: str
    fundamento: str


class EventoAgendado(_Base):
    tipo: str
    data: str
    hora: str | None = None
    modalidade: str | None = None


class ItemComunicacao(_Base):
    id: int
    data: str
    ato: Ato
    resumo: str
    destinatarios: list[str] = Field(default_factory=list)
    providencia: str | None = None
    prazo: Prazo | None = None
    prazo_legal_sugerido: PrazoLegalSugerido | None = None
    evento_agendado: EventoAgendado | None = None
    trecho: str
    # Preenchidos pela conferência (None = não se aplica)
    id_verificado: bool | None = None
    trecho_verificado: bool | None = None
    data_verificada: bool | None = None
    evento_verificado: bool | None = None
    prazo_verificado: bool | None = None
    cancelada_usada: bool | None = None

    @field_validator("ato", mode="before")
    @classmethod
    def _ato(cls, v: Any) -> Any:
        return _enum_ou_outro(v, ATOS)

    @field_validator("destinatarios", mode="before")
    @classmethod
    def _dest(cls, v: Any) -> Any:
        return _lista_de_texto(v)

    @field_validator("trecho", mode="before")
    @classmethod
    def _trecho(cls, v: Any) -> Any:
        return "" if v is None else v

    @property
    def verificado(self) -> bool:
        """Tudo o que se aplica foi conferido na publicação."""
        marcas = (self.id_verificado, self.trecho_verificado, self.data_verificada, self.evento_verificado,
                  self.prazo_verificado)
        return all(m is not False for m in marcas) and not self.cancelada_usada


class PontoAtencao(_Base):
    descricao: str
    nivel: Nivel = "indicio"

    @field_validator("nivel", mode="before")
    @classmethod
    def _nivel(cls, v: Any) -> Any:
        s = _enum(v)
        return s if s in ("indicio", "relevante") else "indicio"


class Cancelada(_Base):
    id: int
    motivo: str | None = None


class RelatorioDJEN(_Base):
    processo: ProcessoInfo
    resumo_situacao: str
    ultimo_ato: UltimoAto | None = None
    comunicacoes: list[ItemComunicacao] = Field(default_factory=list)
    pontos_de_atencao: list[PontoAtencao] = Field(default_factory=list)
    comunicacoes_canceladas: list[Cancelada] = Field(default_factory=list)
    limitacoes: list[str] = Field(default_factory=list)

    @field_validator("comunicacoes", "pontos_de_atencao", "comunicacoes_canceladas", mode="before")
    @classmethod
    def _listas(cls, v: Any) -> Any:
        return [] if v is None else v

    @field_validator("limitacoes", mode="before")
    @classmethod
    def _textos(cls, v: Any) -> Any:
        return _lista_de_texto(v)

    @model_validator(mode="after")
    def _limites(self) -> "RelatorioDJEN":
        if len(self.comunicacoes) > MAX_COMUNICACOES:
            n = len(self.comunicacoes)
            self.comunicacoes = self.comunicacoes[:MAX_COMUNICACOES]
            self.limitacoes.append(f"A IA listou {n} comunicações; mantidas as {MAX_COMUNICACOES} primeiras.")
        if len(self.pontos_de_atencao) > MAX_PONTOS:
            n = len(self.pontos_de_atencao)
            self.pontos_de_atencao = self.pontos_de_atencao[:MAX_PONTOS]
            self.limitacoes.append(f"A IA listou {n} pontos de atenção; mantidos os {MAX_PONTOS} primeiros.")
        return self


__all__ = ["ATOS", "Cancelada", "EventoAgendado", "ItemComunicacao", "PontoAtencao", "Prazo", "PrazoLegalSugerido",
           "ProcessoInfo", "RelatorioDJEN", "UltimoAto"]
