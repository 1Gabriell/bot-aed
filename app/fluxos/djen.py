"""Fluxo DJEN (SISTEMA_DJEN.md, seção 7.1): consulta -> fonte -> normalização -> saída.

Fase 7: só busca, normaliza e grava (`fonte.json`, `consulta.json`, `resumo.md`, `metadados.json`).
A interpretação por IA (uma tarefa por processo) entra na Fase 8.
Erros do DJEN viram uma pasta com a explicação: o processo não quebra.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from app import config
from app.dependencias import cliente_djen
from app.fontes import processo_cnj
from app.fontes.djen.cliente import ClienteDJEN, ErroDJEN, ResultadoConsultaDJEN
from app.fontes.djen.consulta import ConsultaDJEN
from app.fontes.djen.modelos import ProcessoDJEN
from app.fontes.djen.normalizar import agrupar_por_processo, normalizar_itens
from app.saida.gravar import criar_pasta_nomeada, gravar_json, gravar_texto
from app.saida.render_djen import render_falha_fonte, render_resumo_sem_ia
from app.usage import context
from app.usage.store import UsageStore, store_padrao

StatusDJEN = Literal["ok", "vazio", "erro_fonte"]
VERSAO_FORMATO_JSON = 1


class ResultadoFluxoDJEN(BaseModel):
    trace_id: str
    fluxo: str  # djen_processo | djen_oab | djen_parte | djen_livre
    status: StatusDJEN
    pasta: str
    arquivos: list[str]
    processos: list[dict[str, Any]]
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


def _meta_djen(r: ResultadoConsultaDJEN | None, erro: str | None) -> dict[str, Any]:
    if r is None:
        return {"erro": erro}
    return {"count": r.count, "itens": len(r.itens_brutos), "paginas": r.paginas, "requisicoes": r.requisicoes,
            "truncado": r.truncado, "do_cache": r.do_cache, "coletado_em": r.coletado_em, "avisos": r.avisos,
            "erro": None}


def _fonte_json(processos: list[ProcessoDJEN], r: ResultadoConsultaDJEN) -> dict[str, Any]:
    return {
        "versao_formato": VERSAO_FORMATO_JSON,
        "coletado_em": r.coletado_em,
        "processos": [{**p.resumo(), "numero_digitos": p.numero,
                       "partes": [x.model_dump() for x in p.partes],
                       "advogados": [x.model_dump() for x in p.advogados],
                       "comunicacoes": [c.model_dump(mode="json") for c in p.comunicacoes]} for p in processos],
    }


async def consultar(
    consulta: ConsultaDJEN,
    *,
    sem_ia: bool = True,
    sem_cache: bool = False,
    cliente: ClienteDJEN | None = None,
    store: UsageStore | None = None,
    user_id: str | None = None,
) -> ResultadoFluxoDJEN:
    """Executa a consulta e grava a pasta de saída. Na Fase 7 roda sempre sem IA."""
    s = config.get_settings()
    st = store or store_padrao()
    cli = cliente or cliente_djen(st)
    fluxo = f"djen_{consulta.tipo}"

    async with context.trace(user_id=user_id, feature=fluxo) as tr:
        r: ResultadoConsultaDJEN | None = None
        erro: str | None = None
        try:
            async with context.subagent("fonte_djen"):
                r = await cli.buscar(consulta, sem_cache=sem_cache)
        except ErroDJEN as e:
            erro = str(e)

        processos = agrupar_por_processo(normalizar_itens(r.itens_brutos, s.djen_base_url)) if r else []
        status: StatusDJEN = "erro_fonte" if r is None else ("vazio" if not processos else "ok")

        agora = datetime.now(UTC)
        pasta = criar_pasta_nomeada(s.dir_saidas, sufixo_pasta(consulta), agora)
        totais = st.totais_trace(tr.trace_id)
        meta: dict[str, Any] = {
            "fluxo": fluxo,
            "consulta": consulta.resumo_sem_dados_pessoais(),
            "gerado_em": _iso(agora),
            "status": status,
            "djen": _meta_djen(r, erro),
            "processos": len(processos),
            "comunicacoes": sum(len(p.comunicacoes) for p in processos),
            "ia": {"chamada": False, "motivo": "sem_ia" if sem_ia else "fase_7"},
            "custo_djen_usd": totais.externo_usd,
            "custo_ia_usd": totais.llm_usd,
            "custo_total_usd": totais.total_usd,
            "trace_id": tr.trace_id,
            "pasta": str(pasta),
            "ambiente": s.environment,
        }
        gravar_json(pasta, "consulta.json", {
            **consulta.model_dump(mode="json"), "parametros_api": consulta.parametros(), **_meta_djen(r, erro)})
        if r is not None:
            gravar_json(pasta, "fonte.json", _fonte_json(processos, r))
            gravar_texto(pasta, "resumo.md", render_resumo_sem_ia(consulta, processos, meta))
        else:
            gravar_texto(pasta, "resumo.md", render_falha_fonte(consulta, meta, erro or "erro desconhecido"))
        gravar_json(pasta, "metadados.json", meta)
        return ResultadoFluxoDJEN(
            trace_id=tr.trace_id, fluxo=fluxo, status=status, pasta=str(pasta),
            arquivos=sorted(p.name for p in Path(pasta).iterdir()),
            processos=[p.resumo() for p in processos], metadados=meta,
        )


__all__ = ["ResultadoFluxoDJEN", "consultar", "sufixo_pasta"]
