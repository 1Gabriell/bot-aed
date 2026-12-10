"""Leitura dos prompts versionados em `prompts/<versao>.md`."""
from __future__ import annotations

from pathlib import Path


def carregar_prompt(pasta: Path, versao: str) -> str:
    return (Path(pasta) / f"{versao}.md").read_text(encoding="utf-8")
