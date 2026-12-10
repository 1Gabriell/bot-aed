#!/usr/bin/env python3
"""Teste manual do subagente com o backend real, em páginas do cache (0 tokens Jina).

Uso: .venv/bin/python scripts/testar_subagente.py https://example.com [https://books.toscrape.com ...]
     [--modelo haiku] [--backend claude_cli]
Grava a resposta em data/teste_subagente/<slug>.json e os custos em data/usage.db.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from app.nucleo import config  # noqa: E402
from app.nucleo.ia.backends import criar_backend  # noqa: E402
from app.nucleo.ia.prompts import carregar_prompt  # noqa: E402
from app.nucleo.usage import context  # noqa: E402
from app.nucleo.usage.pricing import tabela_padrao  # noqa: E402
from app.nucleo.usage.store import store_padrao  # noqa: E402
from app.web.dependencias import cache_jina  # noqa: E402
from app.web.extracao.jina import pagina_de_resposta  # noqa: E402
from app.web.extracao.url import slug_url, validar_url  # noqa: E402
from app.web.relatorio_pagina import analisar_conteudo  # noqa: E402


async def rodar(url: str, modelo: str, backend_nome: str) -> dict:
    s = config.get_settings()
    url_n = validar_url(url)
    e = cache_jina().ler(url_n)
    if e is None:
        raise SystemExit(f"{url} não está no cache (este script não chama o Jina)")
    p = pagina_de_resposta(e.resposta, url=url_n, variante=e.variante, opcoes=e.opcoes,
                           coletado_em=e.coletado_em, do_cache=True, tokens=e.tokens)
    backend = criar_backend(backend_nome, s, store_padrao(), tabela_padrao())
    async with context.trace(feature="teste_subagente"):
        async with context.subagent("subagente_juridico"):
            r = await analisar_conteudo(
                backend, system=carregar_prompt(s.dir_prompts, s.versao_prompt), versao_prompt=s.versao_prompt,
                modelo=modelo, url_final=p.url_final, titulo=p.titulo, coletado_em=p.coletado_em,
                conteudo=p.conteudo, max_tokens_entrada=s.llm_max_tokens_entrada,
                caracteres_por_token=s.llm_caracteres_por_token,
            )
    saida = s.dir_dados / "teste_subagente"
    saida.mkdir(parents=True, exist_ok=True)
    dados = r.model_dump(mode="json")
    (saida / f"{slug_url(url)}__{modelo}.json").write_text(json.dumps(dados, ensure_ascii=False, indent=2))
    ult = r.respostas[-1]
    print(f"{url}: status={r.status} tentativas={r.tentativas} modelo={r.modelo} "
          f"entrada={ult.tokens_entrada} saída={ult.tokens_saida} custo_informado=US${r.custo_usd:.6f} "
          f"custo_api_sem_cache=US${r.custo_api_sem_cache_usd:.6f} recalculado=US${ult.custo_recalculado_usd:.6f} "
          f"trechos_nao_verificados={r.trechos_nao_verificados}")
    if r.relatorio:
        print(f"  relevância={r.relatorio.relevancia_juridica} tipo={r.relatorio.tipo_fonte} "
              f"infos={len(r.relatorio.informacoes_uteis)} pontos={len(r.relatorio.pontos_de_atencao)}")
    else:
        print("  erros:", r.erros_validacao)
    return dados


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--modelo", default="haiku")
    ap.add_argument("--backend", default=None)
    a = ap.parse_args()
    backend = a.backend or config.get_settings().llm_backend
    for u in a.urls:
        await rodar(u, a.modelo, backend)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
