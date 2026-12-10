"""Número único de processo do CNJ (Resolução 65/2008): `NNNNNNN-DD.AAAA.J.TR.OOOO`.

DV pelo módulo 97 (ISO 7064): `int(N + AAAA + J + TR + OOOO + DD) % 97 == 1`.
Tribunal pelo segmento `J` (justiça) e `TR` (tribunal/UF): SISTEMA_DJEN.md 5.1 e D-050.
"""
from __future__ import annotations

import re

UFS_POR_TR = {
    "01": "AC", "02": "AL", "03": "AP", "04": "AM", "05": "BA", "06": "CE", "07": "DF", "08": "ES",
    "09": "GO", "10": "MA", "11": "MT", "12": "MS", "13": "MG", "14": "PA", "15": "PB", "16": "PR",
    "17": "PE", "18": "PI", "19": "RJ", "20": "RN", "21": "RS", "22": "RO", "23": "RR", "24": "SC",
    "25": "SE", "26": "SP", "27": "TO",
}
UFS = frozenset(UFS_POR_TR.values())
_TJM = {"13": "TJMMG", "21": "TJMRS", "26": "TJMSP"}


class ProcessoInvalido(ValueError):
    """Número de processo com tamanho errado ou dígito verificador inválido."""


def limpar(s: str) -> str:
    """Só os dígitos; exige 20."""
    d = re.sub(r"\D", "", s or "")
    if len(d) != 20:
        raise ProcessoInvalido(f"o número do processo deve ter 20 dígitos (veio com {len(d)})")
    return d


def _partes(d: str) -> tuple[str, str, str, str, str, str]:
    return d[0:7], d[7:9], d[9:13], d[13], d[14:16], d[16:20]


def formatar(d: str) -> str:
    n, dv, ano, j, tr, orig = _partes(limpar(d))
    return f"{n}-{dv}.{ano}.{j}.{tr}.{orig}"


def gerar_dv(sequencial: str, ano: str, justica: str, tribunal: str, origem: str) -> str:
    """Dígito verificador (2 dígitos) para as demais partes do número."""
    base = f"{int(sequencial):07d}{int(ano):04d}{int(justica):01d}{int(tribunal):02d}{int(origem):04d}"
    return f"{98 - (int(base) * 100) % 97:02d}"


def valido(d: str) -> bool:
    try:
        n, dv, ano, j, tr, orig = _partes(limpar(d))
    except ProcessoInvalido:
        return False
    return int(n + ano + j + tr + orig + dv) % 97 == 1


def tribunal(d: str) -> str | None:
    """Sigla do tribunal (como no DJEN) ou None se o segmento não for mapeado."""
    _, _, _, j, tr, _ = _partes(limpar(d))
    if j == "8":
        uf = UFS_POR_TR.get(tr)
        return None if uf is None else ("TJDFT" if uf == "DF" else f"TJ{uf}")
    if j == "5":
        return "TST" if tr == "00" else f"TRT{int(tr)}"
    if j == "4":
        return f"TRF{int(tr)}" if tr != "00" else None
    if j == "6":
        if tr == "00":
            return "TSE"
        uf = UFS_POR_TR.get(tr)
        return f"TRE-{uf}" if uf else None
    if j == "3":
        return "STJ"
    if j == "1":
        return "STF"
    if j == "7":
        return "STM"
    if j == "9":
        return _TJM.get(tr)
    return None


__all__ = ["UFS", "ProcessoInvalido", "formatar", "gerar_dv", "limpar", "tribunal", "valido"]
