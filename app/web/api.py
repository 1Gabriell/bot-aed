"""Rotas da parte web (SISTEMA.md, seção 9): `/analisar` e `/orcamento`."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.nucleo.ia.modelos import ErroConfigModelos
from app.nucleo.usage.pricing import ModeloDesconhecido
from app.web.dependencias import guarda
from app.web.extracao.url import UrlInvalida
from app.web.fluxo import analisar_url

router = APIRouter(tags=["web"])


class PedidoAnalise(BaseModel):
    url: str = Field(..., max_length=4096)
    modelo: str | None = Field(None, description="haiku | sonnet | nome completo")
    backend: Literal["claude_cli", "anthropic_api"] | None = None
    sem_cache: bool = False


@router.post("/analisar")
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


@router.get("/orcamento")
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
