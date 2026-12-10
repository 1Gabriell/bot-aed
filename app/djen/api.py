"""Rotas da parte DJEN (SISTEMA_DJEN.md, seção 8): `/djen/processo`, `/djen/oab` e `/djen/parte`."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.djen.consulta import ConsultaInvalida, consulta_oab, consulta_parte, consulta_processo
from app.djen.fluxo import ResultadoFluxoDJEN, consultar
from app.nucleo.ia.modelos import ErroConfigModelos
from app.nucleo.usage.pricing import ModeloDesconhecido

router = APIRouter(tags=["djen"])


class _PedidoDJEN(BaseModel):
    desde: str | None = Field(None, description="AAAA-MM-DD")
    ate: str | None = Field(None, description="AAAA-MM-DD")
    meio: Literal["D", "E"] | None = None
    modelo: str | None = Field(None, description="haiku | sonnet | opus | id completo")
    backend: Literal["claude_cli", "anthropic_api"] | None = None
    sem_ia: bool = False
    sem_cache: bool = False


class PedidoDjenProcesso(_PedidoDJEN):
    numero_processo: str = Field(..., max_length=40)


class PedidoDjenOab(_PedidoDJEN):
    numero_oab: str = Field(..., max_length=12)
    uf_oab: str = Field(..., max_length=2)
    sigla_tribunal: str | None = Field(None, max_length=12)
    texto: str | None = Field(None, max_length=200)
    max_processos: int | None = Field(None, ge=1, le=100)


class PedidoDjenParte(_PedidoDJEN):
    nome_parte: str = Field(..., max_length=200)
    sigla_tribunal: str = Field(..., max_length=12)
    max_processos: int | None = Field(None, ge=1, le=100)


def _resposta_djen(r: ResultadoFluxoDJEN) -> dict[str, Any]:
    m = r.metadados
    ia = m.get("ia") or {}
    return {
        "status": r.status, "trace_id": r.trace_id, "fluxo": r.fluxo, "pasta": r.pasta,
        "djen": m.get("djen"),
        "processos": [{k: p.get(k) for k in ("numero", "tribunal", "status", "ultima_data", "ultimo_documento",
                                             "comunicacoes", "custo_usd")} for p in r.processos],
        "custos": {"total_usd": m.get("custo_total_usd"), "ia_usd": m.get("custo_ia_usd"),
                   "ia_api_sem_cache_usd": ia.get("custo_api_sem_cache_usd"),
                   "medio_por_processo_usd": ia.get("custo_medio_por_processo_usd")},
    }


async def _executar_djen(consulta_fn: Any, pedido: _PedidoDJEN, max_processos: int | None = None) -> dict[str, Any]:
    try:
        c = consulta_fn()
        r = await consultar(c, sem_ia=pedido.sem_ia, sem_cache=pedido.sem_cache, modelo=pedido.modelo,
                            backend=pedido.backend, max_processos=max_processos)
    except (ConsultaInvalida, ModeloDesconhecido, ErroConfigModelos) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return _resposta_djen(r)


@router.post("/djen/processo")
async def djen_processo(p: PedidoDjenProcesso) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_processo(p.numero_processo, desde=p.desde, ate=p.ate, meio=p.meio), p)


@router.post("/djen/oab")
async def djen_oab(p: PedidoDjenOab) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_oab(p.numero_oab, p.uf_oab, desde=p.desde, ate=p.ate,
                                                     sigla_tribunal=p.sigla_tribunal, meio=p.meio, texto=p.texto),
                                p, p.max_processos)


@router.post("/djen/parte")
async def djen_parte(p: PedidoDjenParte) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_parte(p.nome_parte, p.sigla_tribunal, p.desde, p.ate, meio=p.meio),
                                p, p.max_processos)
