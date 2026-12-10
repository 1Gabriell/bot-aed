"""Fachada de compatibilidade (D-044, D-048): o fluxo de páginas web está em
`app/fluxos/pagina_web.py`.

`analisar_url` continua aqui como função fina: ela passa ao fluxo o `criar_backend` deste módulo,
lido na hora da chamada, para que `monkeypatch.setattr(pipeline, "criar_backend", ...)` funcione.
"""
from __future__ import annotations

from typing import Any

from app.fluxos import pagina_web as _fluxo
from app.fluxos.pagina_web import (
    VERSAO_FORMATO_JSON,
    ResultadoAnalise,
    Status,
    cortado_pelo_jina,
)
from app.ia.backends import criar_backend


async def analisar_url(url: str, **kwargs: Any) -> ResultadoAnalise:
    """Analisa uma URL (ver `app.fluxos.pagina_web.analisar_url`)."""
    kwargs.setdefault("fabrica_backend", criar_backend)
    return await _fluxo.analisar_url(url, **kwargs)


__all__ = ["VERSAO_FORMATO_JSON", "ResultadoAnalise", "Status", "analisar_url", "cortado_pelo_jina", "criar_backend"]
