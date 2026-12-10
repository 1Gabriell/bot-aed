"""Consultas ao DJEN e validação das combinações de filtros (SISTEMA_DJEN.md, seção 5.2).

O cliente só aceita `ConsultaDJEN`, então combinações inválidas não chegam à API.

| tipo       | obrigatórios                                  | padrões                       |
|------------|-----------------------------------------------|-------------------------------|
| `processo` | número (20 dígitos, DV válido)                | sem datas = todas             |
| `oab`      | número da OAB + UF                            | desde = hoje - 7, ate = hoje  |
| `parte`    | nome (2+ palavras) + tribunal + desde + ate   | —                             |
| `livre`    | um filtro-âncora da API                       | —                             |

Combinações úteis:
- "o que saiu para mim esta semana": `oab` (7 dias por padrão)
- "o que saiu no processo X" / "desde a última vez": `processo` (+ `desde`)
- "editais contra a parte Y no TJBA em novembro": `parte` + `meio=E` + tribunal + intervalo
- "OAB só no TRT5": `oab` + `sigla_tribunal=TRT5`
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ValidationError, model_validator

from app.djen import processo_cnj
from app.nucleo import config
from app.nucleo.formato import BRASILIA

ITENS_POR_PAGINA = 100  # nunca 5 (mesmo limite e ritmo, 20x menos itens por requisição)
DIAS_PADRAO_OAB = 7
ANCORAS = ("siglaTribunal", "texto", "nomeParte", "nomeAdvogado", "numeroOab", "numeroProcesso")
FILTROS_LIVRES = frozenset(ANCORAS + ("ufOab", "meio", "dataDisponibilizacaoInicio", "dataDisponibilizacaoFim",
                                      "numeroComunicacao", "orgaoId"))
TipoConsulta = Literal["processo", "oab", "parte", "livre"]


class ConsultaInvalida(ValueError):
    """Combinação de filtros recusada antes de chamar a API."""


def hoje_brasilia() -> date:
    return datetime.now(UTC).astimezone(BRASILIA).date()


def _data(v: Any, campo: str) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        raise ConsultaInvalida(f"{campo}: data inválida {v!r} (use AAAA-MM-DD)") from None


class ConsultaDJEN(BaseModel):
    tipo: TipoConsulta
    numero_processo: str | None = None
    numero_oab: str | None = None
    uf_oab: str | None = None
    nome_parte: str | None = None
    sigla_tribunal: str | None = None
    texto: str | None = None
    meio: Literal["D", "E"] | None = None
    desde: date | None = None
    ate: date | None = None
    filtros: dict[str, str] = {}  # só no tipo `livre`: nomes de parâmetros da API

    @model_validator(mode="before")
    @classmethod
    def _normalizar(cls, v: Any) -> Any:
        if not isinstance(v, dict):
            return v
        v = {k: (x.strip() if isinstance(x, str) else x) for k, x in v.items()}
        v = {k: (None if x == "" else x) for k, x in v.items()}
        for campo in ("desde", "ate"):
            v[campo] = _data(v.get(campo), campo)
        if v.get("meio"):
            v["meio"] = str(v["meio"]).upper()
        return v

    @model_validator(mode="after")
    def _validar(self) -> "ConsultaDJEN":
        s = config.get_settings()
        hoje = hoje_brasilia()
        regras = {"processo": self._v_processo, "oab": self._v_oab, "parte": self._v_parte, "livre": self._v_livre}
        regras[self.tipo](hoje)
        if self.desde and self.ate and self.desde > self.ate:
            raise ConsultaInvalida(f"'desde' ({self.desde}) é depois de 'ate' ({self.ate})")
        for campo in ("desde", "ate"):
            d = getattr(self, campo)
            if d and d > hoje:
                raise ConsultaInvalida(f"'{campo}' ({d}) está no futuro (hoje em Brasília: {hoje})")
        if self.tipo in ("oab", "parte") and self.desde and self.ate:
            dias = (self.ate - self.desde).days
            if dias > s.djen_max_dias_intervalo:
                raise ConsultaInvalida(f"intervalo de {dias} dias passa do máximo de {s.djen_max_dias_intervalo} "
                                       "(DJEN_MAX_DIAS_INTERVALO)")
        return self

    # ----- regras por tipo -----

    def _sobrando(self, permitidos: set[str]) -> None:
        todos = {"numero_processo", "numero_oab", "uf_oab", "nome_parte", "sigla_tribunal", "texto", "meio",
                 "desde", "ate"}
        extras = [c for c in sorted(todos - permitidos) if getattr(self, c) is not None]
        if extras or (self.filtros and self.tipo != "livre"):
            raise ConsultaInvalida(f"filtro não aceito na consulta por {self.tipo}: {', '.join(extras or ['filtros'])}")

    def _v_processo(self, hoje: date) -> None:
        self._sobrando({"numero_processo", "desde", "ate", "meio"})
        if not self.numero_processo:
            raise ConsultaInvalida("informe o número do processo")
        d = processo_cnj.limpar(self.numero_processo)
        if not processo_cnj.valido(d):
            raise ConsultaInvalida(f"número de processo com dígito verificador inválido: {processo_cnj.formatar(d)}")
        self.numero_processo = d

    def _v_oab(self, hoje: date) -> None:
        self._sobrando({"numero_oab", "uf_oab", "sigla_tribunal", "meio", "desde", "ate", "texto"})
        if not self.numero_oab or not self.uf_oab:
            raise ConsultaInvalida("informe o número da OAB e a UF juntos")
        oab = re.sub(r"[\s.]", "", self.numero_oab)
        if not oab.isdigit():
            raise ConsultaInvalida("o número da OAB deve ter só dígitos")
        uf = self.uf_oab.upper()
        if uf not in processo_cnj.UFS:
            raise ConsultaInvalida(f"UF inválida: {self.uf_oab!r}")
        self.numero_oab, self.uf_oab = oab, uf
        if self.ate is None:
            self.ate = hoje
        if self.desde is None:
            self.desde = self.ate - timedelta(days=DIAS_PADRAO_OAB)

    def _v_parte(self, hoje: date) -> None:
        self._sobrando({"nome_parte", "sigla_tribunal", "desde", "ate", "meio"})
        if not self.nome_parte or len(self.nome_parte.split()) < 2:
            raise ConsultaInvalida("o nome da parte precisa ter pelo menos 2 palavras")
        if not self.sigla_tribunal:
            raise ConsultaInvalida("a consulta por parte exige o tribunal (ex.: TJBA)")
        if not self.desde or not self.ate:
            raise ConsultaInvalida("a consulta por parte exige 'desde' e 'ate'")
        self.nome_parte = " ".join(self.nome_parte.split())

    def _v_livre(self, hoje: date) -> None:
        self._sobrando(set())
        desconhecidos = sorted(set(self.filtros) - FILTROS_LIVRES)
        if desconhecidos:
            raise ConsultaInvalida(f"filtro desconhecido na API do DJEN: {', '.join(desconhecidos)} "
                                   f"(aceitos: {', '.join(sorted(FILTROS_LIVRES))})")
        if not any(self.filtros.get(a) for a in ANCORAS):
            raise ConsultaInvalida(f"a consulta livre precisa de pelo menos um destes filtros: {', '.join(ANCORAS)}")
        if "numeroOab" in self.filtros and "ufOab" not in self.filtros:
            raise ConsultaInvalida("numeroOab exige ufOab")
        if "meio" in self.filtros and self.filtros["meio"].upper() not in ("D", "E"):
            raise ConsultaInvalida("meio deve ser D ou E")
        datas = {k: _data(self.filtros.get(k), k) for k in ("dataDisponibilizacaoInicio", "dataDisponibilizacaoFim")}
        self.desde, self.ate = datas["dataDisponibilizacaoInicio"], datas["dataDisponibilizacaoFim"]

    # ----- saída -----

    def parametros(self) -> dict[str, str]:
        """Parâmetros da API (sem `pagina`), sempre com `itensPorPagina=100`."""
        if self.tipo == "livre":
            p = {k: str(v) for k, v in self.filtros.items() if v not in (None, "")}
        else:
            mapa = {"numeroProcesso": self.numero_processo, "numeroOab": self.numero_oab, "ufOab": self.uf_oab,
                    "nomeParte": self.nome_parte, "siglaTribunal": self.sigla_tribunal, "texto": self.texto,
                    "meio": self.meio,
                    "dataDisponibilizacaoInicio": self.desde.isoformat() if self.desde else None,
                    "dataDisponibilizacaoFim": self.ate.isoformat() if self.ate else None}
            p = {k: str(v) for k, v in mapa.items() if v is not None}
        p["itensPorPagina"] = str(ITENS_POR_PAGINA)
        return p

    def chave(self) -> str:
        """sha256 da consulta normalizada (chave do cache e base do registro sem dados pessoais)."""
        return hashlib.sha256(json.dumps(self.parametros(), sort_keys=True).encode("utf-8")).hexdigest()

    def alvo_registro(self) -> str:
        """`target` do `external_calls`: tipo + hash, nunca OAB ou nome (seção 5.3)."""
        return f"djen:{self.tipo}:{self.chave()[:12]}"

    def resumo_sem_dados_pessoais(self) -> str:
        """Para o índice: `oab:BA:***99`, `processo:1234567-33...`, `parte:TJBA:<hash8>`."""
        if self.tipo == "processo":
            return f"processo:{processo_cnj.formatar(self.numero_processo or '')[:10]}..."
        if self.tipo == "oab":
            return f"oab:{self.uf_oab}:***{(self.numero_oab or '')[-2:]}"
        if self.tipo == "parte":
            return f"parte:{self.sigla_tribunal}:{self.chave()[:8]}"
        return f"livre:{self.chave()[:8]}"

    def inclui_hoje(self) -> bool:
        """Sem `ate` ou com `ate` >= hoje: resultado pode mudar ao longo do dia (cache curto)."""
        return self.ate is None or self.ate >= hoje_brasilia()


def criar(**campos: Any) -> ConsultaDJEN:
    """Cria a consulta; erro de validação vira `ConsultaInvalida` com mensagem legível."""
    try:
        return ConsultaDJEN(**campos)
    except ValidationError as e:
        msgs = []
        for err in e.errors():
            m = str(err.get("msg", ""))
            m = m.removeprefix("Value error, ")
            local = ".".join(str(x) for x in err.get("loc", ()))
            msgs.append(f"{local}: {m}" if local else m)
        raise ConsultaInvalida("; ".join(msgs)) from None


def consulta_processo(numero: str, *, desde: Any = None, ate: Any = None, meio: str | None = None) -> ConsultaDJEN:
    return criar(tipo="processo", numero_processo=numero, desde=desde, ate=ate, meio=meio)


def consulta_oab(numero: str, uf: str, *, desde: Any = None, ate: Any = None, sigla_tribunal: str | None = None,
                 meio: str | None = None, texto: str | None = None) -> ConsultaDJEN:
    return criar(tipo="oab", numero_oab=numero, uf_oab=uf, desde=desde, ate=ate,
                        sigla_tribunal=sigla_tribunal, meio=meio, texto=texto)


def consulta_parte(nome: str, sigla_tribunal: str, desde: Any, ate: Any, *, meio: str | None = None) -> ConsultaDJEN:
    return criar(tipo="parte", nome_parte=nome, sigla_tribunal=sigla_tribunal, desde=desde, ate=ate, meio=meio)


def consulta_livre(filtros: dict[str, str]) -> ConsultaDJEN:
    return criar(tipo="livre", filtros=filtros)


__all__ = ["ANCORAS", "ITENS_POR_PAGINA", "ConsultaDJEN", "ConsultaInvalida", "consulta_livre", "consulta_oab",
           "consulta_parte", "consulta_processo", "criar", "hoje_brasilia"]
