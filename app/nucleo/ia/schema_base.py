"""Base dos esquemas Pydantic das respostas da IA, comum às tarefas (D-028, D-055).

Validação tolerante a variações pequenas que não mudam o sentido (acentos e maiúsculas nos
valores de enum, listas vazias como null).
"""
from __future__ import annotations

import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict


def _enum(v: Any) -> Any:
    """'Média' -> 'media', 'Órgão público' -> 'orgao_publico'."""
    if not isinstance(v, str):
        return v
    s = unicodedata.normalize("NFKD", v.strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.replace(" ", "_").replace("-", "_").replace("/", "_")


def _enum_ou_outro(v: Any, validos: tuple[str, ...]) -> Any:
    s = _enum(v)
    return s if s in validos else "outro"


def _lista_de_texto(v: Any) -> Any:
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    if isinstance(v, list):
        return [str(x) for x in v if x is not None and str(x).strip()]
    return v


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")
