"""Conferência antialucinação comum a todas as tarefas de IA (SISTEMA.md 7.3; D-029, D-040).

`trecho_existe` diz se um trecho citado pela IA aparece no texto de origem, tolerando diferenças de
espaços, aspas, travessões, caixa e marcação markdown, e conferindo por partes quando há reticências.
"""
from __future__ import annotations

import re
import unicodedata

_ASPAS = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "´": "'",
                        "–": "-", "—": "-", " ": " "})
_RE_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_RE_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_RE_MARCAS = re.compile(r"[*_`#>|]+")
_RE_ESP = re.compile(r"\s+")
_RE_RETICENCIAS = re.compile(r"\s*(?:\.\.\.|…|\[\.\.\.\]|\(\.\.\.\))\s*")


def normalizar_simples(t: str) -> str:
    """Só Unicode NFC, aspas/travessões uniformes, espaços colapsados e sem caixa (cópia literal)."""
    t = unicodedata.normalize("NFC", t).translate(_ASPAS)
    return _RE_ESP.sub(" ", t).strip().casefold()


def normalizar_texto(t: str) -> str:
    """Normalização usada na conferência dos trechos: Unicode NFC, aspas e travessões
    uniformes, links trocados pelo texto, sem marcação markdown, espaços colapsados, sem caixa."""
    t = unicodedata.normalize("NFC", t).translate(_ASPAS)
    t = _RE_IMG.sub(" ", t)
    t = _RE_LINK.sub(r"\1", t)
    t = _RE_MARCAS.sub(" ", t)
    return _RE_ESP.sub(" ", t).strip().casefold()


def _partes_em_ordem(partes: list[str], fonte: str) -> bool:
    partes = [p for p in partes if p]
    if not partes:
        return False
    pos = 0
    for p in partes:
        i = fonte.find(p, pos)
        if i == -1:
            return False
        pos = i + len(p)
    return True


def trecho_existe(trecho: str, fonte_normalizada: str, fonte_simples: str | None = None) -> bool:
    """O trecho aparece na fonte? Aceita a cópia sem markdown (`fonte_normalizada`), a cópia
    literal (`fonte_simples`, só espaços/aspas normalizados) ou a literal ignorando todos os
    espaços. Trechos com reticências são conferidos por partes, em ordem."""
    t = (trecho or "").strip().strip('"').strip("'")
    pedacos = _RE_RETICENCIAS.split(t)
    if _partes_em_ordem([normalizar_texto(p) for p in pedacos], fonte_normalizada):
        return True
    if fonte_simples is None:
        return False
    if _partes_em_ordem([normalizar_simples(p) for p in pedacos], fonte_simples):
        return True
    # Sem nenhum espaço: páginas com palavras quebradas ("ante  riores", "I  I -")
    return _partes_em_ordem([normalizar_simples(p).replace(" ", "") for p in pedacos], fonte_simples.replace(" ", ""))


class FonteConferivel:
    """Texto de origem já normalizado nas duas formas, para conferir vários trechos."""

    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.normalizado = normalizar_texto(texto)
        self.simples = normalizar_simples(texto)

    def contem(self, trecho: str) -> bool:
        return trecho_existe(trecho, self.normalizado, self.simples)


__all__ = ["FonteConferivel", "normalizar_simples", "normalizar_texto", "trecho_existe"]
