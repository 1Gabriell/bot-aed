"""Comandos da parte web no CLI: `analisar`, `lote` e `orcamento` (cota do Jina)."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.nucleo import config
from app.nucleo.formato import fmt_int, fmt_usd
from app.nucleo.ia.modelos import ErroConfigModelos
from app.nucleo.usage.pricing import ModeloDesconhecido
from app.nucleo.usage.store import store_padrao
from app.web.dependencias import guarda
from app.web.extracao.url import UrlInvalida
from app.web.fluxo import ResultadoAnalise, analisar_url
from app.web.orcamento import guarda_do_processo

COMANDOS = ("analisar", "lote", "orcamento")


def configurar(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    a = sub.add_parser("analisar", help="analisa uma URL e grava o relatório em saidas/")
    a.add_argument("url")
    a.add_argument("--modelo", default=None, help="haiku | sonnet | nome completo do modelo")
    a.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
    a.add_argument("--sem-cache", action="store_true", help="força nova extração (passa pela guarda)")

    lt = sub.add_parser("lote", help="analisa as URLs de um arquivo (uma por linha)")
    lt.add_argument("arquivo")
    lt.add_argument("--modelo", default=None)
    lt.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
    lt.add_argument("--sem-cache", action="store_true")

    sub.add_parser("orcamento", help="cota do Jina: total, consumido, restante")


def executar(args: argparse.Namespace) -> int:
    if args.comando == "orcamento":
        return cmd_orcamento()
    if args.comando == "analisar":
        return cmd_analisar(args.url, args.modelo, args.backend, args.sem_cache)
    return cmd_lote(args.arquivo, args.modelo, args.backend, args.sem_cache)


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


def _resumo(r: ResultadoAnalise) -> str:
    m = r.metadados
    ext = m["extracao"]
    ia = m["ia"]
    jina = f"Jina {fmt_int(ext.get('tokens_jina'))} tokens" + (" (cache)" if ext.get("do_cache") else
                                                               f" (cobrados agora: {fmt_int(ext.get('tokens_cobrados_agora'))})")
    if ia.get("tokens_entrada") is not None:
        ia_txt = (f"IA {ia.get('modelo')} {fmt_int(ia.get('tokens_entrada'))}+{fmt_int(ia.get('tokens_saida'))} tokens, "
                  f"API s/ cache {fmt_usd(ia.get('custo_api_sem_cache_usd'))}")
    else:
        ia_txt = "IA não chamada" + (f" (erro: {ia.get('erro')})" if ia.get("erro") else "")
    rel = (r.relatorio or {}).get("relevancia_juridica", "-")
    extra = f" ({str(ia.get('pct_analisado')).replace('.', ',')}% analisado)" if r.status == "parcial" else ""
    return (f"[{r.status}{extra}] {r.url} | relevância: {rel} | {jina} | {ia_txt} | "
            f"total {fmt_usd(r.custo_total_usd)}\n  pasta: {r.pasta}")


def _orcamento_final() -> str:
    st = guarda().situacao()
    return (f"Jina nesta execução: {fmt_int(st.consumido_execucao)} tokens | consumido total: "
            f"{fmt_int(st.consumido_total)} | restante da cota: {fmt_int(st.restante_cota)}")


def cmd_analisar(url: str, modelo: str | None, backend: str | None, sem_cache: bool) -> int:
    try:
        r = asyncio.run(analisar_url(url, modelo=modelo, backend=backend, sem_cache=sem_cache))
    except UrlInvalida as e:
        print(f"URL recusada: {e}")
        return 2
    except (ModeloDesconhecido, ErroConfigModelos) as e:
        print(f"Modelo de IA inválido: {e}")
        return 2
    print(_resumo(r))
    print(_orcamento_final())
    return 0 if r.status in ("ok", "parcial") else 1


def ler_lista(arquivo: str | Path) -> list[str]:
    urls = []
    for linha in Path(arquivo).read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#"):
            urls.append(linha)
    return urls


async def _lote(urls: list[str], modelo: str | None, backend: str | None, sem_cache: bool) -> tuple[int, int]:
    ok = falhas = 0
    for i, url in enumerate(urls, 1):
        print(f"({i}/{len(urls)}) {url}", flush=True)
        try:
            r = await analisar_url(url, modelo=modelo, backend=backend, sem_cache=sem_cache)
        except UrlInvalida as e:
            print(f"  URL recusada: {e}")
            falhas += 1
            continue
        except (ModeloDesconhecido, ErroConfigModelos) as e:
            print(f"Modelo de IA inválido: {e}. Lote interrompido.")
            falhas += len(urls) - i + 1
            break
        except Exception as e:  # noqa: BLE001 - uma URL com problema não derruba o lote
            print(f"  ERRO inesperado: {type(e).__name__}: {e}")
            falhas += 1
            continue
        print("  " + _resumo(r).replace("\n", "\n  "), flush=True)
        if r.status in ("ok", "parcial"):
            ok += 1
        else:
            falhas += 1
        if r.orcamento_jina_esgotado:
            print("Orçamento do Jina esgotado (guarda recusou a chamada). Lote interrompido.")
            break
    return ok, falhas


def cmd_lote(arquivo: str, modelo: str | None, backend: str | None, sem_cache: bool) -> int:
    urls = ler_lista(arquivo)
    if not urls:
        print("Nenhuma URL no arquivo.")
        return 1
    ok, falhas = asyncio.run(_lote(urls, modelo, backend, sem_cache))
    print(f"Concluído: {ok} com relatório, {falhas} com falha/erro, de {len(urls)} URLs. "
          f"Saídas em {config.get_settings().dir_saidas}")
    print(_orcamento_final())
    return 0
