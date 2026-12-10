"""Modelos Pydantic do relatório (espelham o formato do prompt, SISTEMA.md seção 7.2).

A validação é tolerante a variações pequenas que não mudam o sentido (acentos e maiúsculas nos
valores de enum, itens além do limite), para não gastar uma nova chamada à IA por isso
(DECISOES.md D-028). Campo obrigatório ausente ou tipo errado continua sendo erro.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TipoFonte = Literal[
    "orgao_publico", "legislacao", "empresa_ecommerce", "empresa_institucional",
    "enciclopedia", "noticia", "blog_opiniao", "outro",
]
Relevancia = Literal["alta", "media", "baixa", "nenhuma"]
Categoria = Literal[
    "oferta_preco", "condicoes_venda", "termos_politicas", "prazo", "norma_citada",
    "dado_oficial", "contato", "outro",
]
Nivel = Literal["indicio", "relevante"]

MAX_INFORMACOES = 10
MAX_PONTOS = 6


def _enum(v: Any) -> Any:
    """'Média' -> 'media', 'Órgão público' -> 'orgao_publico'."""
    if not isinstance(v, str):
        return v
    s = unicodedata.normalize("NFKD", v.strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace(" ", "_").replace("-", "_").replace("/", "_")


def _enum_ou_outro(v: Any, validos: tuple[str, ...]) -> Any:
    s = _enum(v)
    return s if s in validos else "outro"


def _lista_de_texto(v: Any) -> Any:
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    if isinstance(v, list):
        return [str(x) for x in v if x is not None and str(x).strip()]
    return v


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Responsavel(_Base):
    nome: str | None = None
    cnpj: str | None = None
    endereco: str | None = None
    contatos: list[str] = Field(default_factory=list)

    @field_validator("contatos", mode="before")
    @classmethod
    def _contatos(cls, v: Any) -> Any:
        return _lista_de_texto(v)


class InformacaoUtil(_Base):
    categoria: Categoria
    descricao: str
    trecho: str
    # preenchido pelo sistema (antialucinação), nunca pela IA
    trecho_verificado: bool | None = None

    @field_validator("categoria", mode="before")
    @classmethod
    def _cat(cls, v: Any) -> Any:
        return _enum_ou_outro(v, Categoria.__args__)

    @field_validator("trecho", mode="before")
    @classmethod
    def _trecho(cls, v: Any) -> Any:
        return "" if v is None else v


class PontoAtencao(_Base):
    descricao: str
    fundamento_possivel: str | None = None
    nivel: Nivel = "indicio"

    @field_validator("nivel", mode="before")
    @classmethod
    def _nivel(cls, v: Any) -> Any:
        return "indicio" if v is None else _enum(v)


class RelatorioIA(_Base):
    titulo: str
    tipo_fonte: TipoFonte
    resumo: str
    relevancia_juridica: Relevancia
    responsavel: Responsavel = Field(default_factory=Responsavel)
    informacoes_uteis: list[InformacaoUtil] = Field(default_factory=list)
    pontos_de_atencao: list[PontoAtencao] = Field(default_factory=list)
    dados_pessoais_expostos: list[str] = Field(default_factory=list)
    datas_relevantes: list[str] = Field(default_factory=list)
    limitacoes: list[str] = Field(default_factory=list)

    @field_validator("tipo_fonte", mode="before")
    @classmethod
    def _tipo(cls, v: Any) -> Any:
        return _enum_ou_outro(v, TipoFonte.__args__)

    @field_validator("relevancia_juridica", mode="before")
    @classmethod
    def _rel(cls, v: Any) -> Any:
        return _enum(v)

    @field_validator("responsavel", mode="before")
    @classmethod
    def _resp(cls, v: Any) -> Any:
        return {} if v is None else v

    @field_validator("informacoes_uteis", "pontos_de_atencao", mode="before")
    @classmethod
    def _listas(cls, v: Any) -> Any:
        return [] if v is None else v

    @field_validator("dados_pessoais_expostos", "datas_relevantes", "limitacoes", mode="before")
    @classmethod
    def _textos(cls, v: Any) -> Any:
        return _lista_de_texto(v)

    @model_validator(mode="after")
    def _limites(self) -> "RelatorioIA":
        if len(self.informacoes_uteis) > MAX_INFORMACOES:
            n = len(self.informacoes_uteis)
            self.informacoes_uteis = self.informacoes_uteis[:MAX_INFORMACOES]
            self.limitacoes.append(f"A IA listou {n} informações úteis; mantidas as {MAX_INFORMACOES} primeiras.")
        if len(self.pontos_de_atencao) > MAX_PONTOS:
            n = len(self.pontos_de_atencao)
            self.pontos_de_atencao = self.pontos_de_atencao[:MAX_PONTOS]
            self.limitacoes.append(f"A IA listou {n} pontos de atenção; mantidos os {MAX_PONTOS} primeiros.")
        return self
