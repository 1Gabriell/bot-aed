"""Detecção de extração insuficiente (SISTEMA.md, seção 6.3; DECISOES.md D-006 e D-025)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

MIN_TOKENS = 150
# Caracteres de texto visível (sem URLs, sem marcação de imagem, sem espaços). A SISTEMA.md
# sugere 400, mas as páginas de e-commerce do webscraper.io (ok, com produtos e preços) têm
# 345 e 380: ver D-025.
MIN_CARACTERES_UTEIS = 200
# Parcela do texto útil em parágrafos com aviso de cookies/erro/bloqueio a partir da qual
# a página é considerada "dominada" por esses avisos.
FRACAO_AVISOS = 0.5

TERMOS_AVISO = (
    "cookie", "ocorreu um erro", "tente novamente", "access denied", "acesso negado", "captcha",
    "robot check", "are you a robot", "não sou um robô", "verify you are human",
    "verifique se você é humano", "enable javascript", "habilite o javascript",
    "ative o javascript", "403 forbidden", "forbidden", "request blocked", "attention required",
    "just a moment", "something went wrong", "algo deu errado", "página não encontrada",
    "page not found", "suas preferências foram salvas",
)

_RE_IMAGEM = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_RE_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_RE_URL = re.compile(r"https?://\S+")
_RE_ESPACO = re.compile(r"\s+")


@dataclass(frozen=True)
class Avaliacao:
    status: Literal["ok", "insuficiente"]
    motivo: str | None
    caracteres_uteis: int
    pede_shadow_dom: bool

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def texto_visivel(conteudo: str) -> str:
    """Remove imagens, troca links pelo texto âncora e apaga URLs soltas."""
    t = _RE_IMAGEM.sub("", conteudo)
    t = _RE_LINK.sub(r"\1", t)
    return _RE_URL.sub("", t)


def _sem_espaco(t: str) -> int:
    return len(_RE_ESPACO.sub("", t))


def fracao_avisos(conteudo: str) -> float:
    paragrafos = [p for p in re.split(r"\n\s*\n", texto_visivel(conteudo)) if p.strip()]
    total = sum(_sem_espaco(p) for p in paragrafos)
    if total == 0:
        return 0.0
    com_aviso = sum(_sem_espaco(p) for p in paragrafos if any(t in p.lower() for t in TERMOS_AVISO))
    return com_aviso / total


def avaliar(conteudo: str, tokens: int | None, aviso: str | None = None) -> Avaliacao:
    conteudo = conteudo or ""
    uteis = _sem_espaco(texto_visivel(conteudo))
    pede_shadow = bool(aviso and "shadow dom" in aviso.lower())
    motivo: str | None = None
    if tokens is not None and tokens < MIN_TOKENS:
        motivo = f"conteúdo muito curto ({tokens} tokens; mínimo {MIN_TOKENS})"
    elif uteis < MIN_CARACTERES_UTEIS:
        motivo = f"pouco texto útil ({uteis} caracteres; mínimo {MIN_CARACTERES_UTEIS})"
    else:
        f = fracao_avisos(conteudo)
        if f >= FRACAO_AVISOS:
            motivo = f"página dominada por avisos de cookies/erro/bloqueio ({f:.0%} do texto)"
    return Avaliacao(
        status="insuficiente" if motivo else "ok",
        motivo=motivo,
        caracteres_uteis=uteis,
        pede_shadow_dom=pede_shadow,
    )
