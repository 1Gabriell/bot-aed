"""CLI: `python -m app <comando>` (SISTEMA.md, seção 9)."""
from __future__ import annotations

import argparse
import sys

from app.cli import executar


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app", description="Extrator jurídico de páginas web")
    sub = p.add_subparsers(dest="comando", required=True)

    a = sub.add_parser("analisar", help="analisa uma URL e grava o relatório em saidas/")
    a.add_argument("url")
    a.add_argument("--modelo", default=None, help="haiku | sonnet | nome completo do modelo")
    a.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
    a.add_argument("--sem-cache", action="store_true", help="força nova extração (passa pela guarda)")

    l = sub.add_parser("lote", help="analisa as URLs de um arquivo (uma por linha)")
    l.add_argument("arquivo")
    l.add_argument("--modelo", default=None)
    l.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
    l.add_argument("--sem-cache", action="store_true")

    sub.add_parser("orcamento", help="cota do Jina: total, consumido, restante")

    c = sub.add_parser("custos", help="custos registrados em data/usage.db")
    c.add_argument("--desde", default=None, help="AAAA-MM-DD")
    c.add_argument("--por", choices=["url", "modelo", "dia", "origem", "fluxo"], default="dia")

    from app.cli_djen import configurar as configurar_djen

    configurar_djen(sub)

    args = p.parse_args(argv)
    return executar(args)


if __name__ == "__main__":
    sys.exit(main())
