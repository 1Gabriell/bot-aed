"""Fluxo DJEN (SISTEMA_DJEN.md, seção 7.1): consulta -> fonte -> normalização -> IA por processo -> saída.

```
trace(feature='djen_<tipo>')
 ├─ subagent('fonte_djen'): cliente.buscar(consulta)
 ├─ normalizar -> processos (mais recente primeiro)
 ├─ 0 processos: relatório "nada publicado" (sem IA)
 ├─ mais de N (DJEN_MAX_PROCESSOS_POR_CONSULTA): analisa os N mais recentes, lista os demais
 └─ para cada processo: subagent('djen_processo'): executar_tarefa(...)  (erro de um não para os outros)
```
`--sem-ia`: só busca, normaliza e grava `fonte.json` + `resumo.md`. Erros do DJEN viram uma pasta
com a explicação: o processo não quebra.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel

from app import config
from app.dependencias import cliente_djen
from app.fontes import processo_cnj
from app.fontes.djen.cliente import ClienteDJEN, ErroDJEN, ResultadoConsultaDJEN
from app.fontes.djen.consulta import ConsultaDJEN
from app.fontes.djen.modelos import ProcessoDJEN
from app.fontes.djen.normalizar import agrupar_por_processo, normalizar_itens
from app.ia import modelos
from app.ia.backends import BackendIA, ErroIA, criar_backend
from app.ia.modelos import ModeloResolvido
from app.ia.motor import ResultadoTarefa, executar_tarefa
from app.ia.schema_djen import RelatorioDJEN
from app.ia.tarefas.djen_processo import NOME as TAREFA
from app.ia.tarefas.djen_processo import EntradaProcesso, TarefaDjenProcesso
from app.ia.tarefas.relatorio_pagina import carregar_prompt
from app.saida.gravar import acrescentar_indice, criar_pasta_nomeada, gravar_json, gravar_texto
from app.saida.render_djen import (
    data_ia_br,
    render_erro_processo,
    render_falha_fonte,
    render_relatorio_processo,
    render_resumo_consulta,
    render_resumo_sem_ia,
)
from app.usage import context
from app.usage.pricing import tabela_padrao
from app.usage.store import UsageStore, store_padrao

StatusDJEN = Literal["ok", "com_falhas", "vazio", "erro_fonte"]
StatusProcesso = Literal["ok", "parcial", "erro_formato", "erro_ia"]
VERSAO_FORMATO_JSON = 1


class ResultadoFluxoDJEN(BaseModel):
    trace_id: str
    fluxo: str  # djen_processo | djen_oab | djen_parte | djen_livre
    status: StatusDJEN
    pasta: str
    arquivos: list[str]
    processos: list[dict[str, Any]]  # analisados (com status) e, no fim, os não analisados
    metadados: dict[str, Any]

    @property
    def custo_total_usd(self) -> float:
        return float(self.metadados.get("custo_total_usd") or 0)


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds").replace("+00:00", "Z")


def sufixo_pasta(c: ConsultaDJEN) -> str:
    """Nome da pasta (D-050). O nome da parte nunca entra no caminho."""
    if c.tipo == "processo":
        return f"djen_processo_{processo_cnj.formatar(c.numero_processo or '')}"
    if c.tipo == "oab":
        return f"djen_oab_{c.uf_oab}{c.numero_oab}"
    if c.tipo == "parte":
        return f"djen_parte_{c.sigla_tribunal}_{c.chave()[:8]}"
    return f"djen_livre_{c.chave()[:8]}"


def resumo_processo(numero: str) -> str:
    """`processo:1234567-33...` (coluna `consulta` do índice, sem o número inteiro)."""
    return f"processo:{processo_cnj.formatar(numero)[:10]}..."


def _meta_djen(r: ResultadoConsultaDJEN | None, erro: str | None) -> dict[str, Any]:
    if r is None:
        return {"erro": erro}
    return {"count": r.count, "itens": len(r.itens_brutos), "paginas": r.paginas, "requisicoes": r.requisicoes,
            "truncado": r.truncado, "do_cache": r.do_cache, "coletado_em": r.coletado_em, "avisos": r.avisos,
            "erro": None}


def _fonte_processo(p: ProcessoDJEN) -> dict[str, Any]:
    return {**p.resumo(), "numero_digitos": p.numero,
            "partes": [x.model_dump() for x in p.partes], "advogados": [x.model_dump() for x in p.advogados],
            "comunicacoes": [c.model_dump(mode="json") for c in p.comunicacoes]}


def _fonte_json(processos: list[ProcessoDJEN], coletado_em: str | None) -> dict[str, Any]:
    return {"versao_formato": VERSAO_FORMATO_JSON, "coletado_em": coletado_em,
            "processos": [_fonte_processo(p) for p in processos]}


# ---------- análise de um processo ----------

class AnaliseProcesso(BaseModel):
    processo: ProcessoDJEN
    status: StatusProcesso
    resultado: ResultadoTarefa | None = None
    erro_ia: str | None = None
    agent_run_id: str
    custo: dict[str, float]

    @property
    def relatorio(self) -> RelatorioDJEN | None:
        return self.resultado.resposta if self.resultado and self.resultado.status == "ok" else None


async def _analisar_processo(p: ProcessoDJEN, backend: BackendIA, res: ModeloResolvido, system: str,
                             coletado_em: str, st: UsageStore) -> AnaliseProcesso:
    s = config.get_settings()
    entrada = EntradaProcesso(p, coletado_em, s.djen_max_tokens_entrada_processo, s.llm_caracteres_por_token)
    r: ResultadoTarefa | None = None
    erro: str | None = None
    async with context.subagent(TAREFA) as ctx:
        try:
            r = await executar_tarefa(backend, TarefaDjenProcesso(), entrada, res, system,
                                      caracteres_por_token=s.llm_caracteres_por_token)
        except ErroIA as e:
            erro = str(e)
        run_id = ctx.agent_run_id
    if r is None:
        status: StatusProcesso = "erro_ia"
    elif r.status == "erro_formato":
        status = "erro_formato"
    else:
        status = "parcial" if r.parcial else "ok"
    return AnaliseProcesso(processo=p, status=status, resultado=r, erro_ia=erro, agent_run_id=run_id,
                           custo=st.custo_llm_agente(run_id))


def _meta_ia_processo(a: AnaliseProcesso, res: ModeloResolvido, backend_nome: str) -> dict[str, Any]:
    r = a.resultado
    base: dict[str, Any] = {"chamada": True, "backend": backend_nome, "modelo": res.modelo,
                            "versao_prompt": res.versao_prompt, "status": a.status, "erro": a.erro_ia,
                            "chamadas": a.custo["chamadas"], "custo_informado_usd": a.custo["custo_usd"],
                            "custo_api_sem_cache_usd": a.custo["custo_api_sem_cache_usd"]}
    if r is None:
        return base
    return {**base, "backend": r.backend, "modelo": r.modelo, "tentativas": r.tentativas,
            "erros_validacao": r.erros_validacao, "tokens_entrada": r.tokens_entrada, "tokens_saida": r.tokens_saida,
            "tokens_cache": r.tokens_cache, "tokens_entrada_estimados": r.tokens_estimados_entrada,
            "custo_recalculado_usd": r.custo_recalculado_usd, "falhas_verificacao": r.falhas_verificacao,
            "total_falhas_verificacao": r.total_falhas_verificacao, "parcial": r.parcial,
            "pct_analisado": r.pct_analisado, "preparacao": r.detalhes_preparacao,
            "session_ids": [x.session_id for x in r.respostas if x.session_id],
            "message_ids": [x.message_id for x in r.respostas if x.message_id],
            "latencia_ms": sum(x.latency_ms or 0 for x in r.respostas)}


def _gravar_processo(pasta: Path, a: AnaliseProcesso, meta_proc: dict[str, Any]) -> None:
    p, r = a.processo, a.resultado
    rel = a.relatorio
    rel_json: dict[str, Any] = {
        "versao_formato": VERSAO_FORMATO_JSON, "status": a.status, "processo": p.numero_formatado,
        "tribunal": p.tribunal, "consultado_em": (meta_proc.get("djen") or {}).get("coletado_em"),
        "parcial": bool(r and r.parcial), "preparacao": r.detalhes_preparacao if r else None,
        "falhas_verificacao": r.falhas_verificacao if r else None,
        "relatorio": rel.model_dump(mode="json") if rel else None, "falha": None,
    }
    if rel is not None:
        md = render_relatorio_processo(rel, p, meta_proc)
    elif a.status == "erro_formato":
        assert r is not None
        rel_json["falha"] = {"tipo": "erro_formato", "erros": r.erros_validacao}
        gravar_texto(pasta, "resposta_bruta_ia.txt", r.resposta_bruta or "")
        md = render_erro_processo(p, meta_proc, "A resposta da IA não veio no formato esperado",
                                  "A IA respondeu duas vezes fora do formato JSON pedido. As respostas brutas estão em "
                                  "`resposta_bruta_ia.txt`. Tente de novo ou use outro modelo (`--modelo sonnet`).")
    else:
        rel_json["falha"] = {"tipo": "erro_ia", "erro": a.erro_ia}
        md = render_erro_processo(p, meta_proc, "Não foi possível chamar a IA",
                                  f"Erro: {a.erro_ia}\n\nA consulta ao DJEN funcionou; tente a análise de novo mais tarde.")
    gravar_texto(pasta, "relatorio.md", md)
    gravar_json(pasta, "relatorio.json", rel_json)
    gravar_json(pasta, "fonte.json", {"versao_formato": VERSAO_FORMATO_JSON,
                                      "coletado_em": rel_json["consultado_em"], "processos": [_fonte_processo(p)]})


def _resumo_linha(a: AnaliseProcesso, relatorio_rel: str | None, custo: float) -> dict[str, Any]:
    rel = a.relatorio
    eventos = prazos = ultimo = ""
    if rel is not None:
        eventos = "; ".join(f"{data_ia_br(i.evento_agendado.data)} {i.evento_agendado.hora or ''} {i.evento_agendado.tipo}".strip()
                            for i in rel.comunicacoes if i.evento_agendado)
        prazos = "; ".join(f"{i.prazo.quantidade_texto} {i.prazo.unidade} ({data_ia_br(i.data)})"
                           for i in rel.comunicacoes if i.prazo)
        if rel.ultimo_ato:
            ultimo = f"{data_ia_br(rel.ultimo_ato.data)} — {rel.ultimo_ato.descricao}"
    if not ultimo and a.processo.ultima:
        u = a.processo.ultima
        ultimo = f"{u.data_disponibilizacao.strftime('%d/%m/%Y')} — {u.tipo_documento or ''}"
    return {"numero": a.processo.numero_formatado, "tribunal": a.processo.tribunal, "status": a.status,
            "ultimo_ato": ultimo, "eventos": eventos, "prazos": prazos, "custo_usd": custo, "relatorio": relatorio_rel}


# ---------- fluxo ----------

async def consultar(
    consulta: ConsultaDJEN,
    *,
    sem_ia: bool = False,
    sem_cache: bool = False,
    modelo: str | None = None,
    backend: str | BackendIA | None = None,
    max_processos: int | None = None,
    cliente: ClienteDJEN | None = None,
    store: UsageStore | None = None,
    user_id: str | None = None,
    fabrica_backend: Callable[..., BackendIA] | None = None,
) -> ResultadoFluxoDJEN:
    """Executa a consulta e grava a pasta de saída. Levanta `ModeloDesconhecido`/`ErroConfigModelos`
    antes de qualquer chamada se o modelo pedido for inválido."""
    s = config.get_settings()
    st = store or store_padrao()
    cli = cliente or cliente_djen(st)
    fluxo = f"djen_{consulta.tipo}"
    limite = max_processos if max_processos and max_processos > 0 else s.djen_max_processos_por_consulta

    res: ModeloResolvido | None = None
    backend_obj: BackendIA | None = None
    if not sem_ia:
        tabela = tabela_padrao()
        res = modelos.resolver(TAREFA, modelo, backend=backend if isinstance(backend, str) else None,
                               settings=s, tabela=tabela)
        backend_obj = backend if backend is not None and not isinstance(backend, str) else \
            (fabrica_backend or criar_backend)(res.backend, s, st, tabela)

    async with context.trace(user_id=user_id, feature=fluxo) as tr:
        r: ResultadoConsultaDJEN | None = None
        erro: str | None = None
        try:
            async with context.subagent("fonte_djen"):
                r = await cli.buscar(consulta, sem_cache=sem_cache)
        except ErroDJEN as e:
            erro = str(e)

        processos = agrupar_por_processo(normalizar_itens(r.itens_brutos, s.djen_base_url)) if r else []
        analisar = processos[:limite] if res is not None else []
        nao_analisados = [{**p.resumo(), "motivo": f"limite de {limite} processos por consulta "
                           "(DJEN_MAX_PROCESSOS_POR_CONSULTA ou --max-processos)"} for p in processos[limite:]] \
            if res is not None else []

        analises: list[AnaliseProcesso] = []
        if res is not None and backend_obj is not None and analisar:
            system = carregar_prompt(s.dir_prompts, res.versao_prompt or "djen_processo_v1")
            coletado = r.coletado_em if r else _iso(datetime.now(UTC))
            for p in analisar:  # sequencial (D-053); erro de um processo não para os outros
                analises.append(await _analisar_processo(p, backend_obj, res, system, coletado, st))

        if r is None:
            status: StatusDJEN = "erro_fonte"
        elif not processos:
            status = "vazio"
        elif any(a.status in ("erro_formato", "erro_ia") for a in analises):
            status = "com_falhas"
        else:
            status = "ok"

        agora = datetime.now(UTC)
        pasta = criar_pasta_nomeada(s.dir_saidas, sufixo_pasta(consulta), agora)
        meta_djen = _meta_djen(r, erro)
        backend_nome = getattr(backend_obj, "nome", None) or (res.backend if res else None)
        processos_saida: list[dict[str, Any]] = []
        linhas_resumo: list[dict[str, Any]] = []
        linhas_indice: list[dict[str, Any]] = []
        raiz_e_processo = consulta.tipo == "processo" and len(analises) == 1 and not nao_analisados

        for a in analises:
            pasta_proc = pasta if raiz_e_processo else pasta / "processos" / a.processo.numero_formatado
            pasta_proc.mkdir(parents=True, exist_ok=True)
            meta_proc: dict[str, Any] = {
                "fluxo": fluxo, "consulta": consulta.resumo_sem_dados_pessoais(), "gerado_em": _iso(agora),
                "processo": a.processo.numero_formatado, "tribunal": a.processo.tribunal, "status": a.status,
                "djen": {**meta_djen, "requisicoes_da_consulta": meta_djen.get("requisicoes")},
                "ia": _meta_ia_processo(a, res, backend_nome or "?") if res else {"chamada": False},
                "custo_ia_usd": a.custo["custo_usd"], "custo_djen_usd": 0.0, "custo_total_usd": a.custo["custo_usd"],
                "trace_id": tr.trace_id, "agent_run_id": a.agent_run_id, "pasta": str(pasta_proc),
                "ambiente": s.environment,
            }
            _gravar_processo(pasta_proc, a, meta_proc)
            if not raiz_e_processo:
                gravar_json(pasta_proc, "metadados.json", meta_proc)
            rel_path = "relatorio.md" if raiz_e_processo else f"processos/{a.processo.numero_formatado}/relatorio.md"
            linhas_resumo.append(_resumo_linha(a, rel_path, a.custo["custo_usd"]))
            ia = meta_proc["ia"]
            linhas_indice.append({
                "gerado_em": meta_proc["gerado_em"], "url": "", "status": a.status, "modelo": ia.get("modelo") or "",
                "tokens_ia_entrada": ia.get("tokens_entrada"), "tokens_ia_saida": ia.get("tokens_saida"),
                "custo_total_usd": f"{a.custo['custo_usd']:.8f}", "pasta": _relativo(pasta_proc, s.dir_saidas),
                "fluxo": fluxo, "consulta": resumo_processo(a.processo.numero),
            })
            processos_saida.append({**a.processo.resumo(), "status": a.status, "custo_usd": a.custo["custo_usd"],
                                    "pasta": str(pasta_proc)})
        processos_saida += [{**x, "status": "nao_analisado"} for x in nao_analisados]

        totais = st.totais_trace(tr.trace_id)
        n_ok = sum(1 for a in analises if a.status in ("ok", "parcial"))
        custo_ia = sum(a.custo["custo_usd"] for a in analises)
        custo_api = sum(a.custo["custo_api_sem_cache_usd"] for a in analises)
        meta: dict[str, Any] = {
            "fluxo": fluxo, "consulta": consulta.resumo_sem_dados_pessoais(), "gerado_em": _iso(agora),
            "status": status, "djen": meta_djen, "processos": len(processos),
            "comunicacoes": sum(len(p.comunicacoes) for p in processos),
            "ia": ({"chamada": False, "motivo": "sem_ia"} if res is None else {
                "chamada": bool(analises), "backend": backend_nome, "modelo": res.modelo,
                "versao_prompt": res.versao_prompt, "processos_analisados": len(analises), "processos_ok": n_ok,
                "processos_com_erro": len(analises) - n_ok, "nao_analisados": len(nao_analisados),
                "tokens_entrada": sum((a.resultado.tokens_entrada if a.resultado else 0) for a in analises),
                "tokens_saida": sum((a.resultado.tokens_saida if a.resultado else 0) for a in analises),
                "custo_informado_usd": custo_ia, "custo_api_sem_cache_usd": custo_api,
                "custo_medio_por_processo_usd": custo_ia / len(analises) if analises else None,
                "custo_medio_api_sem_cache_usd": custo_api / len(analises) if analises else None,
            }),
            "custo_djen_usd": totais.externo_usd, "custo_ia_usd": totais.llm_usd,
            "custo_total_usd": totais.total_usd, "trace_id": tr.trace_id, "pasta": str(pasta),
            "ambiente": s.environment,
        }
        if raiz_e_processo:  # um só processo: os metadados da raiz levam também os do processo (7.2)
            a = analises[0]
            meta["processo"] = a.processo.numero_formatado
            meta["status_processo"] = a.status
            meta["agent_run_id"] = a.agent_run_id
            meta["ia"] = {**_meta_ia_processo(a, res, backend_nome or "?"), **{k: v for k, v in meta["ia"].items()
                                                                                if k.startswith("processos") or k == "nao_analisados"}}

        gravar_json(pasta, "consulta.json", {
            **consulta.model_dump(mode="json"), "parametros_api": consulta.parametros(), **meta_djen})
        if r is None:
            nome = "relatorio.md" if consulta.tipo == "processo" else "resumo.md"
            gravar_texto(pasta, nome, render_falha_fonte(consulta, meta, erro or "erro desconhecido"))
        elif res is None:
            gravar_json(pasta, "fonte.json", _fonte_json(processos, r.coletado_em))
            gravar_texto(pasta, "resumo.md", render_resumo_sem_ia(consulta, processos, meta))
        elif not processos:
            nome = "relatorio.md" if consulta.tipo == "processo" else "resumo.md"
            gravar_texto(pasta, nome, render_resumo_sem_ia(consulta, [], meta, nota_sem_ia=False))
        elif not raiz_e_processo:
            gravar_texto(pasta, "resumo.md", render_resumo_consulta(consulta, linhas_resumo, nao_analisados, meta))
        gravar_json(pasta, "metadados.json", meta)

        if res is not None:
            for linha in linhas_indice:
                acrescentar_indice(s.dir_saidas, linha)
            if not raiz_e_processo:  # linha de resumo da consulta (OAB/parte/livre, vazio ou erro)
                acrescentar_indice(s.dir_saidas, {
                    "gerado_em": meta["gerado_em"], "url": "", "status": status,
                    "modelo": res.modelo if analises else "", "tokens_ia_entrada": meta["ia"].get("tokens_entrada"),
                    "tokens_ia_saida": meta["ia"].get("tokens_saida"), "custo_total_usd": f"{totais.total_usd:.8f}",
                    "pasta": _relativo(pasta, s.dir_saidas), "fluxo": fluxo,
                    "consulta": consulta.resumo_sem_dados_pessoais(),
                })
        return ResultadoFluxoDJEN(
            trace_id=tr.trace_id, fluxo=fluxo, status=status, pasta=str(pasta),
            arquivos=sorted(x.name for x in Path(pasta).iterdir()),
            processos=processos_saida if res is not None else [p.resumo() for p in processos], metadados=meta,
        )


def _relativo(p: Path, base: Path) -> str:
    try:
        return str(p.relative_to(base))
    except ValueError:
        return str(p)


__all__ = ["AnaliseProcesso", "ResultadoFluxoDJEN", "consultar", "resumo_processo", "sufixo_pasta"]
