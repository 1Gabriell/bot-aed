"""API HTTP (SISTEMA.md, seção 9; SISTEMA_DJEN.md, seção 8). Sem autenticação: rodar só em 127.0.0.1.

    .venv/bin/uvicorn app.api:app --host 127.0.0.1 --port 8000

Ponto de montagem (D-055): rotas comuns aqui; as de cada parte ligada em `PARTES` vêm do
`router` de `app/<parte>/api.py`.
"""
from __future__ import annotations

import importlib
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import VERSAO
from app.nucleo import config
from app.nucleo.usage.store import store_padrao

CLIENTES_LOCAIS = {"127.0.0.1", "::1", "localhost", "testclient"}


async def somente_local(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Defesa extra: mesmo que alguém suba o uvicorn em 0.0.0.0, só clientes locais são atendidos."""
    host = request.client.host if request.client else None
    if host not in CLIENTES_LOCAIS:
        return JSONResponse({"detail": "acesso permitido só a partir da própria máquina"}, status_code=403)
    return await call_next(request)


async def health() -> dict[str, str]:
    return {"status": "ok"}


async def custos(por: Literal["url", "modelo", "dia", "origem", "fluxo"] = "dia", desde: str | None = None) -> dict[str, Any]:
    return {"por": por, "desde": desde, "linhas": store_padrao().custos(por=por, desde=desde)}


def criar_app() -> FastAPI:
    """Monta a API com as rotas comuns e as das partes ligadas em `PARTES`."""
    api = FastAPI(title="bot-aed — relatórios para advogado (páginas web e DJEN)", version=VERSAO)
    api.middleware("http")(somente_local)
    api.get("/health")(health)
    api.get("/admin/custos")(custos)
    for parte in config.get_settings().partes_ligadas:
        api.include_router(importlib.import_module(f"app.{parte}.api").router)
    return api


app = criar_app()
