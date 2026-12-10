"""CLI: `python -m app <comando>` (SISTEMA.md, seção 9; SISTEMA_DJEN.md, seção 8).

Ponto de montagem (D-055): registra os comandos do núcleo e das partes ligadas em `PARTES`.
"""
from __future__ import annotations

import argparse
import importlib
import sys
from types import ModuleType

from app.nucleo import cli as cli_nucleo
from app.nucleo import config


def _modulos_cli() -> list[ModuleType]:
    partes = config.get_settings().partes_ligadas
    return [cli_nucleo] + [importlib.import_module(f"app.{p}.cli") for p in partes]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app", description="bot-aed: relatórios para advogado a partir de "
                                "páginas web e do DJEN")
    sub = p.add_subparsers(dest="comando", required=True)
    modulos = _modulos_cli()
    for m in modulos:
        m.configurar(sub)
    args = p.parse_args(argv)
    for m in modulos:
        if args.comando in m.COMANDOS:
            return int(m.executar(args))
    raise SystemExit(f"comando desconhecido: {args.comando}")


if __name__ == "__main__":
    sys.exit(main())
