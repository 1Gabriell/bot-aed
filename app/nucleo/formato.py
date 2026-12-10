"""Formatação comum às duas partes: horário de Brasília, dólares e números no formato brasileiro."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

try:
    from zoneinfo import ZoneInfo

    BRASILIA: Any = ZoneInfo("America/Sao_Paulo")
except Exception:  # noqa: BLE001 - sem base de fusos: Brasília não tem horário de verão desde 2019
    BRASILIA = timezone(timedelta(hours=-3), "BRT")


def para_brasilia(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M") + " (horário de Brasília)"


def usd(v: float | None) -> str:
    """Valor para relatório: 4 casas a partir de 1 centavo, 6 abaixo disso."""
    if v is None:
        return "-"
    casas = 4 if v >= 0.01 else 6
    return f"US$ {v:.{casas}f}".replace(".", ",")


def inteiro(n: int | None) -> str:
    return "-" if n is None else f"{n:,}".replace(",", ".")


def fmt_int(n: int | float | None) -> str:
    """Inteiro para a saída do CLI (aceita float)."""
    return "-" if n is None else f"{int(n):,}".replace(",", ".")


def fmt_usd(v: float | None, casas: int = 6) -> str:
    """Valor para a saída do CLI, com casas fixas."""
    return "-" if v is None else f"US$ {v:.{casas}f}".replace(".", ",")
