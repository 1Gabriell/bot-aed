"""API HTTP (SISTEMA.md, seção 9). Sem autenticação: rodar só em 127.0.0.1.

    .venv/bin/uvicorn app.api:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import VERSAO
from app.dependencias import guarda
from app.extracao.url import UrlInvalida
from app.fluxos.djen import ResultadoFluxoDJEN, consultar
from app.fontes.djen.consulta import ConsultaInvalida, consulta_oab, consulta_parte, consulta_processo
from app.ia.modelos import ErroConfigModelos
from app.pipeline import analisar_url
from app.usage.pricing import ModeloDesconhecido
from app.usage.store import store_padrao

app = FastAPI(title="bot-aed — extrator jurídico de páginas web", version=VERSAO)

CLIENTES_LOCAIS = {"127.0.0.1", "::1", "localhost", "testclient"}


@app.middleware("http")
async def somente_local(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Defesa extra: mesmo que alguém suba o uvicorn em 0.0.0.0, só clientes locais são atendidos."""
    host = request.client.host if request.client else None
    if host not in CLIENTES_LOCAIS:
        return JSONResponse({"detail": "acesso permitido só a partir da própria máquina"}, status_code=403)
    return await call_next(request)


class PedidoAnalise(BaseModel):
    url: str = Field(..., max_length=4096)
    modelo: str | None = Field(None, description="haiku | sonnet | nome completo")
    backend: Literal["claude_cli", "anthropic_api"] | None = None
    sem_cache: bool = False


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/analisar")
async def analisar(p: PedidoAnalise) -> dict[str, Any]:
    try:
        r = await analisar_url(p.url, modelo=p.modelo, backend=p.backend, sem_cache=p.sem_cache)
    except UrlInvalida as e:
        raise HTTPException(status_code=422, detail=f"URL recusada: {e}") from None
    except (ModeloDesconhecido, ErroConfigModelos) as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    m = r.metadados
    return {
        "status": r.status,
        "trace_id": r.trace_id,
        "url": r.url,
        "url_final": r.url_final,
        "pasta": r.pasta,
        "relatorio": r.relatorio,
        "falha": (m.get("extracao") or {}).get("motivo_falha") if r.status == "falha_extracao" else None,
        "custos": {
            "total_usd": m.get("custo_total_usd"),
            "jina_usd": m.get("custo_jina_usd"),
            "ia_usd": m.get("custo_ia_usd"),
            "ia_api_sem_cache_usd": (m.get("ia") or {}).get("custo_api_sem_cache_usd"),
            "tokens_jina": (m.get("extracao") or {}).get("tokens_jina"),
            "jina_do_cache": (m.get("extracao") or {}).get("do_cache"),
            "tokens_ia_entrada": (m.get("ia") or {}).get("tokens_entrada"),
            "tokens_ia_saida": (m.get("ia") or {}).get("tokens_saida"),
        },
        "orcamento_jina_esgotado": r.orcamento_jina_esgotado,
    }


@app.get("/orcamento")
async def orcamento() -> dict[str, int]:
    st = guarda().situacao()
    return {
        "cota_total": st.cota_total,
        "consumido_total": st.consumido_total,
        "restante_cota": st.restante_cota,
        "limite_total": st.limite_total,
        "disponivel_ate_limite": st.disponivel_ate_limite,
        "max_por_execucao": st.max_por_execucao,
        "consumido_execucao": st.consumido_execucao,
        "reserva_por_pagina": st.reserva_por_pagina,
    }


@app.get("/admin/custos")
async def custos(por: Literal["url", "modelo", "dia", "origem", "fluxo"] = "dia", desde: str | None = None) -> dict[str, Any]:
    return {"por": por, "desde": desde, "linhas": store_padrao().custos(por=por, desde=desde)}


# ---------- DJEN (SISTEMA_DJEN.md, seção 8) ----------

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


@app.post("/djen/processo")
async def djen_processo(p: PedidoDjenProcesso) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_processo(p.numero_processo, desde=p.desde, ate=p.ate, meio=p.meio), p)


@app.post("/djen/oab")
async def djen_oab(p: PedidoDjenOab) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_oab(p.numero_oab, p.uf_oab, desde=p.desde, ate=p.ate,
                                                     sigla_tribunal=p.sigla_tribunal, meio=p.meio, texto=p.texto),
                                p, p.max_processos)


@app.post("/djen/parte")
async def djen_parte(p: PedidoDjenParte) -> dict[str, Any]:
    return await _executar_djen(lambda: consulta_parte(p.nome_parte, p.sigla_tribunal, p.desde, p.ate, meio=p.meio),
                                p, p.max_processos)
