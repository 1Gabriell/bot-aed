"""Cache local das consultas ao DJEN (SISTEMA_DJEN.md, seção 5.3).

`data/cache_djen/<sha256 da consulta normalizada>.json`, com a data da coleta. Validade:
24 h se a consulta termina antes de hoje; 30 min se inclui hoje ou não tem datas (comunicações
podem ser canceladas depois). Fica fora do git: tem nomes de partes e advogados.
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


class CacheDJEN:
    def __init__(self, pasta: Path) -> None:
        self.pasta = Path(pasta)

    def caminho(self, chave: str) -> Path:
        return self.pasta / f"{chave}.json"

    def ler(self, chave: str, validade: timedelta, agora: datetime | None = None) -> dict[str, Any] | None:
        p = self.caminho(chave)
        if not p.exists():
            return None
        try:
            dados = json.loads(p.read_text(encoding="utf-8"))
            coletado = datetime.fromisoformat(str(dados["coletado_em"]).replace("Z", "+00:00"))
        except (ValueError, KeyError):
            return None  # corrompido: tratado como ausente
        if (agora or datetime.now(UTC)) - coletado > validade:
            return None
        return dados

    def gravar(self, chave: str, dados: dict[str, Any]) -> Path:
        self.pasta.mkdir(parents=True, exist_ok=True)
        p = self.caminho(chave)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return p
