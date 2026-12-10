#!/usr/bin/env python3
"""Semente do sistema (idempotente): 0 tokens Jina.

1. Importa as 13 extrações de `experimentos/2026-12-10-sites-teste/raw/*.json` para o cache
   local, como entradas fixas (não expiram) da variante padrão (DECISOES.md D-015, D-023).
2. Grava em `external_calls` a linha de consumo da coleta: 228.067 tokens.

Uso: .venv/bin/python scripts/seed.py
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.nucleo import config  # noqa: E402
from app.nucleo.usage.pricing import custo_externo, tabela_padrao  # noqa: E402
from app.nucleo.usage.store import store_padrao  # noqa: E402
from app.web.dependencias import cache_jina  # noqa: E402
from app.web.extracao.cache import VARIANTE_PADRAO, EntradaCache  # noqa: E402
from app.web.extracao.url import normalizar_url  # noqa: E402

PASTA = RAIZ / "experimentos" / "2026-12-10-sites-teste"
TARGET_SEMENTE = "seed:experimentos/2026-12-10-sites-teste"
TOTAL_ESPERADO = 228_067
OPCOES_COLETA = {
    "Accept": "application/json",
    "observacao": "coleta do experimento de 2026-12-10, sem X-Max-Tokens e sem X-Retain-Images",
}


def _iso_mtime(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def semear(pasta: Path = PASTA) -> dict[str, int]:
    resultados = json.loads((pasta / "jina_resultados.json").read_text(encoding="utf-8"))
    total = sum(r["jina_tokens"] for r in resultados)
    if total != TOTAL_ESPERADO:
        raise SystemExit(f"soma dos tokens do experimento = {total}, esperado {TOTAL_ESPERADO}")

    cache = cache_jina()
    importadas = ja_existiam = 0
    for r in resultados:
        bruto = pasta / "raw" / f"{r['slug']}.json"
        resposta = json.loads(bruto.read_text(encoding="utf-8"))
        url_n = normalizar_url(r["url"])
        atual = cache.ler(url_n, VARIANTE_PADRAO)
        if atual is not None and atual.origem == "seed":
            ja_existiam += 1
            continue
        cache.gravar(
            EntradaCache(
                url=r["url"], url_normalizada=url_n, variante=VARIANTE_PADRAO,
                coletado_em=_iso_mtime(bruto), opcoes=OPCOES_COLETA, origem="seed", fixo=True,
                tokens=r["jina_tokens"], resposta=resposta,
            )
        )
        importadas += 1

    store = store_padrao()
    semente_gravada = 0
    if not store.existe_externo("jina_reader", TARGET_SEMENTE):
        tabela = tabela_padrao()
        store.registrar_externo(
            provider="jina_reader", ctx=None, target=TARGET_SEMENTE, units=TOTAL_ESPERADO,
            pricing_version=tabela.version, cost_usd=custo_externo("jina_reader", TOTAL_ESPERADO, tabela),
            status="ok", usage={"origem": "experimentos/2026-12-10-sites-teste/jina_resultados.json",
                                "paginas": len(resultados)},
            ts=_iso_mtime(pasta / "jina_resultados.json"),
        )
        semente_gravada = 1
    return {"importadas": importadas, "ja_existiam": ja_existiam, "semente_gravada": semente_gravada,
            "total_paginas": len(resultados)}


def main() -> int:
    s = config.get_settings()
    r = semear()
    print(f"Cache: {r['importadas']} páginas importadas, {r['ja_existiam']} já existiam "
          f"(total {r['total_paginas']}) em {s.dir_cache_jina}")
    print("Consumo do Jina: semente de 228.067 tokens " + ("gravada." if r["semente_gravada"] else "já existia."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
