"""Extração com verificação de qualidade e uma nova tentativa (SISTEMA.md, seção 6.3)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.web.extracao.cache import VARIANTE_PADRAO, VARIANTE_SHADOW
from app.web.extracao.jina import ClienteJina, ErroJina, PaginaJina
from app.web.extracao.qualidade import Avaliacao, avaliar
from app.web.orcamento import OrcamentoJinaEsgotado


class Tentativa(BaseModel):
    variante: str
    do_cache: bool | None = None
    tokens: int | None = None
    chamadas_http: int = 0
    tokens_cobrados_agora: int = 0
    qualidade: str | None = None
    motivo: str | None = None
    aviso_jina: str | None = None
    erro: str | None = None


class ResultadoExtracao(BaseModel):
    status: Literal["ok", "falha"]
    pagina: PaginaJina | None = None
    tentativas: list[Tentativa]
    motivo_falha: str | None = None
    orcamento_esgotado: bool = False  # alguma tentativa foi barrada pela guarda do Jina

    @property
    def tokens_cobrados_agora(self) -> int:
        return sum(t.tokens_cobrados_agora for t in self.tentativas)


def _tentativa(p: PaginaJina, av: Avaliacao) -> Tentativa:
    return Tentativa(
        variante=p.variante, do_cache=p.do_cache, tokens=p.tokens, chamadas_http=p.chamadas_http,
        tokens_cobrados_agora=p.tokens_cobrados_agora, qualidade=av.status, motivo=av.motivo,
        aviso_jina=p.aviso,
    )


def _erro(variante: str, e: Exception) -> Tentativa:
    cobrados = e.tokens_cobrados if isinstance(e, ErroJina) else 0
    return Tentativa(variante=variante, erro=str(e), tokens_cobrados_agora=cobrados)


async def extrair_pagina(cliente: ClienteJina, url: str, *, sem_cache: bool = False) -> ResultadoExtracao:
    tentativas: list[Tentativa] = []
    try:
        p1 = await cliente.ler(url, variante=VARIANTE_PADRAO, usar_cache=not sem_cache)
    except (ErroJina, OrcamentoJinaEsgotado) as e:
        tentativas.append(_erro(VARIANTE_PADRAO, e))
        return ResultadoExtracao(status="falha", tentativas=tentativas, motivo_falha=str(e),
                                 orcamento_esgotado=isinstance(e, OrcamentoJinaEsgotado))
    av1 = avaliar(p1.conteudo, p1.tokens, p1.aviso)
    tentativas.append(_tentativa(p1, av1))
    if av1.ok and not av1.pede_shadow_dom:
        return ResultadoExtracao(status="ok", pagina=p1, tentativas=tentativas)

    # Uma nova tentativa com shadow DOM + browser (gasta tokens: passa pela guarda)
    try:
        p2 = await cliente.ler(url, variante=VARIANTE_SHADOW, usar_cache=not sem_cache)
    except (ErroJina, OrcamentoJinaEsgotado) as e:
        tentativas.append(_erro(VARIANTE_SHADOW, e))
        esgotado = isinstance(e, OrcamentoJinaEsgotado)
        if av1.ok:
            return ResultadoExtracao(status="ok", pagina=p1, tentativas=tentativas, orcamento_esgotado=esgotado)
        return ResultadoExtracao(
            status="falha", pagina=p1, tentativas=tentativas, orcamento_esgotado=esgotado,
            motivo_falha=f"{av1.motivo}; nova tentativa com shadow DOM falhou: {e}",
        )
    av2 = avaliar(p2.conteudo, p2.tokens, None)
    tentativas.append(_tentativa(p2, av2))
    if av2.ok:
        return ResultadoExtracao(status="ok", pagina=p2, tentativas=tentativas)
    if av1.ok:
        return ResultadoExtracao(status="ok", pagina=p1, tentativas=tentativas)
    return ResultadoExtracao(
        status="falha", pagina=p2, tentativas=tentativas,
        motivo_falha=f"{av1.motivo}; com shadow DOM + browser: {av2.motivo}",
    )
