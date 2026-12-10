"""Implementação dos comandos do CLI. Saída em português, números no formato brasileiro."""
from __future__ import annotations

import argparse

from app import config
from app.usage.budget import guarda_do_processo
from app.usage.store import store_padrao


def fmt_int(n: int | float | None) -> str:
    return "-" if n is None else f"{int(n):,}".replace(",", ".")


def fmt_usd(v: float | None, casas: int = 6) -> str:
    return "-" if v is None else f"US$ {v:.{casas}f}".replace(".", ",")


def cmd_orcamento() -> int:
    s = config.get_settings()
    st = guarda_do_processo(store_padrao(), s).situacao()
    print("Orçamento do Jina Reader")
    print(f"  Cota total da chave:        {fmt_int(st.cota_total)} tokens")
    print(f"  Consumido (registrado):     {fmt_int(st.consumido_total)} tokens")
    print(f"  Restante da cota:           {fmt_int(st.restante_cota)} tokens")
    print(f"  Limite rígido de uso:       {fmt_int(st.limite_total)} tokens "
          f"(disponível até o limite: {fmt_int(st.disponivel_ate_limite)})")
    print(f"  Máximo por execução:        {fmt_int(st.max_por_execucao)} tokens "
          f"(reserva por página: {fmt_int(st.reserva_por_pagina)})")
    print(f"  Gasto nesta execução:       {fmt_int(st.consumido_execucao)} tokens")
    if st.consumido_total == 0:
        print("  Aviso: nenhum consumo registrado. Rode `.venv/bin/python scripts/seed.py`.")
    return 0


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
    if args.comando == "orcamento":
        return cmd_orcamento()
    if args.comando == "custos":
        return cmd_custos(args.desde, args.por)
    if args.comando in ("analisar", "lote"):
        from app.cli_analise import cmd_analisar, cmd_lote

        if args.comando == "analisar":
            return cmd_analisar(args.url, args.modelo, args.backend, args.sem_cache)
        return cmd_lote(args.arquivo, args.modelo, args.backend, args.sem_cache)
    if args.comando == "djen":
        from app.cli_djen import executar as executar_djen

        return executar_djen(args)
    raise SystemExit(f"comando desconhecido: {args.comando}")
