"""Comando `custos` do CLI (comum às duas partes). Saída em português, números no formato brasileiro."""
from __future__ import annotations

import argparse

from app.nucleo.formato import fmt_int, fmt_usd
from app.nucleo.usage.store import store_padrao

COMANDOS = ("custos",)


def configurar(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    c = sub.add_parser("custos", help="custos registrados em data/usage.db")
    c.add_argument("--desde", default=None, help="AAAA-MM-DD")
    c.add_argument("--por", choices=["url", "modelo", "dia", "origem", "fluxo"], default="dia")


def cmd_custos(desde: str | None, por: str) -> int:
    linhas = store_padrao().custos(por=por, desde=desde)  # type: ignore[arg-type]
    if not linhas:
        print("Nenhum custo registrado.")
        return 0
    print(f"Custos por {por}" + (f" desde {desde}" if desde else ""))
    print(f"{'tipo':<8} {por:<42} {'origem':<16} {'chamadas':>8} {'tokens/unid.':>14} {'custo':>16} {'API s/ cache':>16}")
    total = 0.0
    for r in linhas:
        if r["tipo"] == "ia":
            toks = f"{fmt_int(r['tokens_entrada'])}+{fmt_int(r['tokens_saida'])}"
            extra = fmt_usd(r["custo_api_estimado_usd"])
        else:
            toks = fmt_int(r["unidades"])
            extra = ""
        total += r["custo_usd"] or 0
        print(f"{r['tipo']:<8} {str(r['chave'])[:42]:<42} {r['origem']:<16} {r['chamadas']:>8} "
              f"{toks:>14} {fmt_usd(r['custo_usd']):>16} {extra:>16}")
    print(f"Total (equivalente em API, origens somadas só para referência): {fmt_usd(total)}")
    return 0


def executar(args: argparse.Namespace) -> int:
    return cmd_custos(args.desde, args.por)
