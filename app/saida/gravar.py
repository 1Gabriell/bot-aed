"""Pasta de saída por execução + `indice.csv` (SISTEMA.md, seção 8.1)."""
from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from app.extracao.url import slug_url
from app.saida.render import BRASILIA

COLUNAS_INDICE = [
    "gerado_em", "url", "status", "relevancia_juridica", "tokens_jina", "jina_do_cache", "modelo",
    "tokens_ia_entrada", "tokens_ia_saida", "custo_total_usd", "pasta",
    "fluxo", "consulta",  # Fase 8 (SISTEMA_DJEN.md 7.2): sempre no fim da linha
]
_lock = threading.Lock()


def criar_pasta(dir_saidas: Path, url: str, quando: datetime) -> Path:
    """`saidas/AAAA-MM-DD/HHMMSS_<slug>/`, com data e hora de Brasília (D-031). Nunca sobrescreve."""
    return criar_pasta_nomeada(dir_saidas, slug_url(url), quando)


def criar_pasta_nomeada(dir_saidas: Path, sufixo: str, quando: datetime) -> Path:
    """`saidas/AAAA-MM-DD/HHMMSS_<sufixo>/` (Brasília). Nunca sobrescreve: acrescenta `_2`, `_3`..."""
    local = quando.astimezone(BRASILIA)
    base = Path(dir_saidas) / local.strftime("%Y-%m-%d")
    nome = f"{local.strftime('%H%M%S')}_{sufixo}"
    with _lock:
        base.mkdir(parents=True, exist_ok=True)
        pasta = base / nome
        n = 2
        while pasta.exists():
            pasta = base / f"{nome}_{n}"
            n += 1
        pasta.mkdir()
    return pasta


def _escrever(p: Path, texto: str) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, p)


def gravar_arquivos(
    pasta: Path,
    *,
    relatorio_md: str,
    relatorio_json: dict[str, Any],
    conteudo_extraido: str,
    metadados: dict[str, Any],
    resposta_bruta: str | None = None,
) -> list[str]:
    _escrever(pasta / "relatorio.md", relatorio_md)
    _escrever(pasta / "relatorio.json", json.dumps(relatorio_json, ensure_ascii=False, indent=2) + "\n")
    _escrever(pasta / "conteudo_extraido.md", conteudo_extraido)
    _escrever(pasta / "metadados.json", json.dumps(metadados, ensure_ascii=False, indent=2) + "\n")
    if resposta_bruta is not None:
        _escrever(pasta / "resposta_bruta_ia.txt", resposta_bruta)
    return sorted(p.name for p in pasta.iterdir())


def _arquivar_cabecalho_antigo(arq: Path) -> Path | None:
    """Se o `indice.csv` tem outro cabeçalho, renomeia para `indice_ate_AAAA-MM-DD.csv` (D-053)."""
    if not arq.exists() or arq.stat().st_size == 0:
        return None
    with arq.open(encoding="utf-8", newline="") as f:
        cabecalho = next(csv.reader(f), [])
    if cabecalho == COLUNAS_INDICE:
        return None
    hoje = datetime.now(BRASILIA).strftime("%Y-%m-%d")
    destino = arq.with_name(f"indice_ate_{hoje}.csv")
    n = 2
    while destino.exists():
        destino = arq.with_name(f"indice_ate_{hoje}_{n}.csv")
        n += 1
    os.replace(arq, destino)
    return destino


def acrescentar_indice(dir_saidas: Path, linha: dict[str, Any]) -> Path:
    arq = Path(dir_saidas) / "indice.csv"
    with _lock:
        arq.parent.mkdir(parents=True, exist_ok=True)
        _arquivar_cabecalho_antigo(arq)
        novo = not arq.exists() or arq.stat().st_size == 0
        with arq.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS_INDICE, extrasaction="ignore")
            if novo:
                w.writeheader()
            w.writerow({k: ("" if linha.get(k) is None else linha.get(k)) for k in COLUNAS_INDICE})
    return arq


def gravar_texto(pasta: Path, nome: str, texto: str) -> Path:
    p = Path(pasta) / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    _escrever(p, texto)
    return p


def gravar_json(pasta: Path, nome: str, dados: Any) -> Path:
    return gravar_texto(pasta, nome, json.dumps(dados, ensure_ascii=False, indent=2) + "\n")
