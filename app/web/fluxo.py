"""Fluxo `pagina_web` (SISTEMA.md, seção 2): URL -> extração -> IA -> relatório + custos.

Cada análise é um `trace_id`. A extração roda no subagente `extrator_jina` e a IA no
`subagente_juridico`, então as duas ficam no mesmo trace em `data/usage.db`.
Erros de extração, de orçamento e da IA viram um relatório explicado: o processo não quebra.
O modelo vem de `config/modelos.yaml` (tarefa `relatorio_pagina`), nunca fixo aqui.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel

from app.nucleo import config
from app.nucleo.gravar import acrescentar_indice, criar_pasta_nomeada, gravar_arquivos
from app.nucleo.ia import modelos
from app.nucleo.ia.backends import BackendIA, ErroIA, criar_backend
from app.nucleo.ia.prompts import carregar_prompt
from app.nucleo.usage import context
from app.nucleo.usage.pricing import tabela_padrao
from app.nucleo.usage.store import UsageStore, store_padrao
from app.web.dependencias import cliente_jina
from app.web.extracao.extrator import ResultadoExtracao, extrair_pagina
from app.web.extracao.jina import ClienteJina, PaginaJina
from app.web.extracao.url import slug_url, validar_url
from app.web.relatorio_pagina import NOME as TAREFA
from app.web.relatorio_pagina import ResultadoSubagente, analisar_conteudo
from app.web.render import render_erro, render_falha_extracao, render_relatorio

Status = Literal["ok", "parcial", "falha_extracao", "erro_formato", "erro_ia"]
VERSAO_FORMATO_JSON = 1


class ResultadoAnalise(BaseModel):
    trace_id: str
    url: str
    url_final: str | None
    status: Status
    pasta: str
    arquivos: list[str]
    relatorio: dict[str, Any] | None
    metadados: dict[str, Any]
    orcamento_jina_esgotado: bool = False

    @property
    def custo_total_usd(self) -> float:
        return float(self.metadados.get("custo_total_usd") or 0)


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds").replace("+00:00", "Z")


def cortado_pelo_jina(pagina: PaginaJina | None) -> int | None:
    """Devolve o limite `X-Max-Tokens` se a página chegou nele (provavelmente cortada), senão None."""
    if pagina is None:
        return None
    try:
        limite = int((pagina.opcoes or {}).get("X-Max-Tokens") or 0)
    except (TypeError, ValueError):
        return None
    return limite if limite and pagina.tokens >= int(limite * 0.99) else None


def _meta_extracao(ext: ResultadoExtracao, pagina: PaginaJina | None) -> dict[str, Any]:
    return {
        "cortado_no_limite_jina": cortado_pelo_jina(pagina),
        "status": ext.status,
        "tokens_jina": pagina.tokens if pagina else None,
        "do_cache": pagina.do_cache if pagina else None,
        "origem_cache": pagina.origem_cache if pagina else None,
        "variante": pagina.variante if pagina else None,
        "opcoes": pagina.opcoes if pagina else None,
        "aviso_jina": pagina.aviso if pagina else None,
        "http_status_site": pagina.http_status_site if pagina else None,
        "tentativas": [t.model_dump() for t in ext.tentativas],
        "chamadas_http": sum(t.chamadas_http for t in ext.tentativas),
        "tokens_cobrados_agora": ext.tokens_cobrados_agora,
        "motivo_falha": ext.motivo_falha,
        "orcamento_esgotado": ext.orcamento_esgotado,
    }


def _meta_ia(r: ResultadoSubagente | None, modelo: str, backend: str, versao: str, erro: str | None = None) -> dict[str, Any]:
    if r is None:
        return {"chamada": erro is not None, "backend": backend, "modelo": modelo if erro else None,
                "versao_prompt": versao, "erro": erro}
    ent = sum(x.tokens_entrada for x in r.respostas)
    return {
        "chamada": True,
        "backend": r.backend,
        "modelo": r.modelo,
        "versao_prompt": r.versao_prompt,
        "status": r.status,
        "tentativas": r.tentativas,
        "erros_validacao": r.erros_validacao,
        "tokens_entrada": ent,
        "tokens_saida": sum(x.tokens_saida for x in r.respostas),
        "tokens_cache": sum(x.tokens_cache for x in r.respostas),
        "tokens_entrada_estimados": r.tokens_estimados_entrada,
        "custo_informado_usd": r.custo_usd,
        "custo_recalculado_usd": sum(x.custo_recalculado_usd for x in r.respostas),
        "custo_api_sem_cache_usd": r.custo_api_sem_cache_usd,
        "parcial": r.parcial,
        "pct_analisado": r.pct_analisado,
        "session_ids": [x.session_id for x in r.respostas if x.session_id],
        "message_ids": [x.message_id for x in r.respostas if x.message_id],
        "latencia_ms": sum(x.latency_ms or 0 for x in r.respostas),
    }


async def analisar_url(
    url: str,
    *,
    modelo: str | None = None,
    backend: str | BackendIA | None = None,
    sem_cache: bool = False,
    cliente: ClienteJina | None = None,
    store: UsageStore | None = None,
    user_id: str | None = None,
    fabrica_backend: Callable[..., BackendIA] | None = None,
) -> ResultadoAnalise:
    """Analisa uma URL. Levanta `UrlInvalida` (URL recusada) ou `ModeloDesconhecido` antes de
    qualquer chamada."""
    s = config.get_settings()
    url_n = validar_url(url)
    st = store or store_padrao()
    cli = cliente or cliente_jina(st)
    tabela = tabela_padrao()
    res = modelos.resolver(TAREFA, modelo, backend=backend if isinstance(backend, str) else None,
                           settings=s, tabela=tabela)
    modelo_nome = res.modelo
    if backend is None or isinstance(backend, str):
        backend_obj: BackendIA = (fabrica_backend or criar_backend)(res.backend, s, st, tabela)
    else:
        backend_obj = backend
    versao = res.versao_prompt or s.versao_prompt

    async with context.trace(user_id=user_id, feature="analise_url") as tr:
        st.registrar_analise(trace_id=tr.trace_id, url=url_n, modelo=modelo_nome)
        async with context.subagent("extrator_jina"):
            ext = await extrair_pagina(cli, url_n, sem_cache=sem_cache)
        pagina = ext.pagina

        r: ResultadoSubagente | None = None
        erro_ia: str | None = None
        if ext.status == "ok" and pagina is not None:
            try:
                async with context.subagent("subagente_juridico"):
                    r = await analisar_conteudo(
                        backend_obj, system=carregar_prompt(s.dir_prompts, versao), versao_prompt=versao,
                        modelo=res, url_final=pagina.url_final, titulo=pagina.titulo,
                        coletado_em=pagina.coletado_em, conteudo=pagina.conteudo,
                        max_tokens_entrada=s.llm_max_tokens_entrada, caracteres_por_token=s.llm_caracteres_por_token,
                    )
            except ErroIA as e:
                erro_ia = str(e)

        if ext.status != "ok":
            status: Status = "falha_extracao"
        elif r is None:
            status = "erro_ia"
        elif r.status == "erro_formato":
            status = "erro_formato"
        else:
            status = "parcial" if r.parcial else "ok"

        agora = datetime.now(UTC)
        pasta = criar_pasta_nomeada(s.dir_saidas, slug_url(url_n), agora)  # D-031
        totais = st.totais_trace(tr.trace_id)
        conteudo = pagina.conteudo if pagina else ""
        meta: dict[str, Any] = {
            "url": url_n,
            "url_final": pagina.url_final if pagina else None,
            "titulo": pagina.titulo if pagina else None,
            "coletado_em": pagina.coletado_em if pagina else None,
            "gerado_em": _iso(agora),
            "sha256_conteudo": hashlib.sha256(conteudo.encode("utf-8")).hexdigest() if pagina else None,
            "caracteres_conteudo": len(conteudo),
            "status": status,
            "extracao": _meta_extracao(ext, pagina),
            "ia": _meta_ia(r, modelo_nome, getattr(backend_obj, "nome", "?"), versao, erro_ia),
            "trechos_nao_verificados": r.trechos_nao_verificados if r else 0,
            "custo_jina_usd": totais.externo_usd,
            "custo_ia_usd": totais.llm_usd,
            "custo_total_usd": totais.total_usd,
            "trace_id": tr.trace_id,
            "pasta": str(pasta),
            "ambiente": s.environment,
        }

        rel_json: dict[str, Any] = {
            "versao_formato": VERSAO_FORMATO_JSON,
            "status": status,
            "url": url_n,
            "url_final": meta["url_final"],
            "coletado_em": meta["coletado_em"],
            "parcial": bool(r and r.parcial),
            "pct_analisado": r.pct_analisado if r else None,
            "relatorio": r.relatorio.model_dump(mode="json") if r and r.relatorio else None,
            "falha": None,
        }
        resposta_bruta = None
        if status in ("ok", "parcial"):
            assert r is not None and r.relatorio is not None
            md = render_relatorio(r.relatorio, meta)
        elif status == "falha_extracao":
            rel_json["falha"] = {"tipo": "falha_extracao", "motivo": ext.motivo_falha,
                                 "sugestao": "abrir manualmente / enviar print"}
            md = render_falha_extracao(meta)
        elif status == "erro_formato":
            assert r is not None
            resposta_bruta = r.resposta_bruta
            rel_json["falha"] = {"tipo": "erro_formato", "erros": r.erros_validacao}
            md = render_erro(meta, "A resposta da IA não veio no formato esperado",
                             "A IA respondeu duas vezes fora do formato JSON pedido. As respostas brutas estão "
                             "em `resposta_bruta_ia.txt`. Tente de novo ou use outro modelo (`--modelo sonnet`).")
        else:
            rel_json["falha"] = {"tipo": "erro_ia", "erro": erro_ia}
            md = render_erro(meta, "Não foi possível chamar a IA",
                             f"Erro: {erro_ia}\n\nA extração da página funcionou; tente a análise de novo mais tarde.")

        arquivos = gravar_arquivos(pasta, relatorio_md=md, relatorio_json=rel_json,
                                   conteudo_extraido=conteudo, metadados=meta, resposta_bruta=resposta_bruta)
        ia = meta["ia"]
        acrescentar_indice(s.dir_saidas, {
            "gerado_em": meta["gerado_em"], "url": url_n, "status": status,
            "relevancia_juridica": r.relatorio.relevancia_juridica if r and r.relatorio else "",
            "tokens_jina": meta["extracao"]["tokens_jina"], "jina_do_cache": meta["extracao"]["do_cache"],
            "modelo": ia.get("modelo") or "", "tokens_ia_entrada": ia.get("tokens_entrada"),
            "tokens_ia_saida": ia.get("tokens_saida"), "custo_total_usd": f"{totais.total_usd:.8f}",
            "pasta": _relativo(pasta, s.dir_saidas), "fluxo": "pagina_web", "consulta": "",
        })
        st.registrar_analise(trace_id=tr.trace_id, url=url_n, status=status, modelo=modelo_nome, pasta=str(pasta))
        return ResultadoAnalise(
            trace_id=tr.trace_id, url=url_n, url_final=meta["url_final"], status=status, pasta=str(pasta),
            arquivos=arquivos, relatorio=rel_json["relatorio"], metadados=meta,
            orcamento_jina_esgotado=ext.orcamento_esgotado,
        )


def _relativo(p: Path, base: Path) -> str:
    try:
        return str(p.relative_to(base))
    except ValueError:
        return str(p)
