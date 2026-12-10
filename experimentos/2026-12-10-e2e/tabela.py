#!/usr/bin/env python3
"""Monta as tabelas do RESULTADOS.md a partir das pastas em saidas/ (metadados.json).

Uso: .venv/bin/python experimentos/2026-12-10-e2e/tabela.py [--desde 2026-12-10T04:40:00Z]
Imprime Markdown: uma linha por análise (a mais recente de cada URL+modelo).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def br(v: float, casas: int = 6) -> str:
    return f"{v:.{casas}f}".replace(".", ",")


def inteiro(n) -> str:
    return "-" if n is None else f"{int(n):,}".replace(",", ".")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="")
    a = ap.parse_args()
    metas = []
    for p in sorted((RAIZ / "saidas").glob("*/*/metadados.json")):
        m = json.loads(p.read_text())
        if m["gerado_em"] >= a.desde:
            rel = json.loads((p.parent / "relatorio.json").read_text())
            m["_relevancia"] = ((rel.get("relatorio") or {}).get("relevancia_juridica")) or "-"
            m["_pasta"] = str(p.parent.relative_to(RAIZ))
            metas.append(m)
    ultimas: dict[tuple[str, str], dict] = {}
    for m in metas:
        ultimas[(m["url"], (m["ia"] or {}).get("modelo") or "-")] = m
    print("| URL | Modelo | Status | Tokens Jina | Do cache? | Jina cobrado agora | Tokens IA (entrada+saída) "
          "| Custo informado (US$) | Custo API s/ cache (US$) | Relevância | Trechos não verif. | Pasta |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (url, modelo), m in ultimas.items():
        ext, ia = m["extracao"], m["ia"] or {}
        st = m["status"] + (f" ({br(ia.get('pct_analisado') or 0, 1)}%)" if m["status"] == "parcial" else "")
        toks_ia = f"{inteiro(ia.get('tokens_entrada'))}+{inteiro(ia.get('tokens_saida'))}" if ia.get("tokens_entrada") is not None else "-"
        print(f"| {url} | {modelo.replace('claude-', '')} | {st} | {inteiro(ext.get('tokens_jina'))} | "
              f"{'sim' if ext.get('do_cache') else 'não'} | {inteiro(ext.get('tokens_cobrados_agora'))} | {toks_ia} | "
              f"{br(m['custo_total_usd'])} | {br((ia.get('custo_api_sem_cache_usd') or 0) + (m.get('custo_jina_usd') or 0))} | "
              f"{m['_relevancia']} | {m.get('trechos_nao_verificados', 0)} | `{m['_pasta']}` |")


if __name__ == "__main__":
    main()
