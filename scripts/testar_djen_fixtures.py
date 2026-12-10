"""Teste manual da Fase 8: IA de verdade (backend configurado, `claude_cli` por padrão) sobre as
fixtures sintéticas do DJEN, com o DJEN simulado (nenhuma requisição real).

    .venv/bin/python scripts/testar_djen_fixtures.py [--modelo haiku] [--so processo|oab]

Dados fictícios (tests/fixtures/djen/): sem problema de privacidade. Gera pastas em `saidas/`.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

import httpx
import respx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.djen.cache import CacheDJEN  # noqa: E402
from app.djen.cliente import ClienteDJEN  # noqa: E402
from app.djen.consulta import consulta_oab, consulta_processo  # noqa: E402
from app.djen.fluxo import consultar  # noqa: E402
from app.nucleo import config  # noqa: E402
from app.nucleo.formato import usd  # noqa: E402
from app.nucleo.usage.pricing import tabela_padrao  # noqa: E402
from app.nucleo.usage.store import store_padrao  # noqa: E402

FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "djen"
CASOS = {
    "processo": ("comunicacoes_processo", lambda: consulta_processo("1234567-33.2026.8.05.0001")),
    "oab": ("comunicacoes_oab", lambda: consulta_oab("99999", "BA", desde="2026-12-01", ate="2026-12-09")),
}


async def rodar(caso: str, modelo: str | None) -> None:
    nome, fabrica = CASOS[caso]
    corpo = json.loads((FIX / f"{nome}.example.json").read_text(encoding="utf-8"))
    s = config.get_settings()
    # Cache temporário: as respostas simuladas nunca vão para data/cache_djen/ (seriam servidas a
    # uma consulta real com os mesmos filtros).
    with tempfile.TemporaryDirectory(prefix="bot_aed_djen_fix_") as tmp, respx.mock() as m:
        m.get(url__startswith=s.djen_base_url).mock(return_value=httpx.Response(200, json=corpo))
        cli = ClienteDJEN(s, store_padrao(), tabela_padrao(), CacheDJEN(Path(tmp)))
        r = await consultar(fabrica(), modelo=modelo, sem_cache=True, cliente=cli)
    ia = r.metadados.get("ia") or {}
    print(f"[{caso}] status={r.status} processos={len(r.processos)} custo={usd(r.custo_total_usd)} "
          f"modelo={ia.get('modelo')} pasta={r.pasta}")
    for p in r.processos:
        print(f"   - {p['numero']}: {p.get('status')} {usd(p.get('custo_usd'))}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelo", default=None)
    ap.add_argument("--so", choices=sorted(CASOS), default=None)
    a = ap.parse_args()
    for caso in ([a.so] if a.so else list(CASOS)):
        asyncio.run(rodar(caso, a.modelo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
