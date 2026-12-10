"""Comandos `analisar` e `lote` do CLI."""
from __future__ import annotations

import asyncio
from pathlib import Path

from app import config
from app.cli import fmt_int, fmt_usd
from app.dependencias import guarda
from app.extracao.url import UrlInvalida
from app.ia.modelos import ErroConfigModelos
from app.usage.pricing import ModeloDesconhecido
from app.pipeline import ResultadoAnalise, analisar_url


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
