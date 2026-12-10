"""Renderização das consultas ao DJEN (SISTEMA_DJEN.md, seção 7).

Fase 7: `resumo.md` sem interpretação (`--sem-ia`) e o relatório de falha da fonte.
Datas exibidas em DD/MM/AAAA; horários em Brasília.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.fontes.djen.consulta import ConsultaDJEN
from app.fontes.djen.modelos import Comunicacao, ProcessoDJEN
from app.saida.render import inteiro, para_brasilia, usd

MAX_TEXTO_SEM_IA = 1500
AVISO_HOMONIMOS = "A busca por nome pode trazer homônimos; confira partes e advogados."
AVISO_FINAL = (
    "*Gerado automaticamente a partir das publicações do DJEN na data da consulta. Não substitui a "
    "leitura integral das publicações nem o controle de prazos do escritório.*"
)
TIPOS = {"processo": "processo", "oab": "OAB", "parte": "nome da parte", "livre": "filtros livres"}


def data_br(d: date | str | None) -> str:
    if d is None:
        return "-"
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return d.strftime("%d/%m/%Y")


def _celula(t: Any) -> str:
    return " ".join(str(t if t is not None else "-").split()).replace("|", "/")


def descrever_consulta(c: ConsultaDJEN) -> str:
    """Filtros em linguagem simples (vai só para arquivos em `saidas/`, fora do git)."""
    partes: list[str] = []
    if c.tipo == "processo":
        from app.fontes import processo_cnj

        partes.append(f"processo {processo_cnj.formatar(c.numero_processo or '')}")
    elif c.tipo == "oab":
        partes.append(f"OAB {c.numero_oab}/{c.uf_oab}")
    elif c.tipo == "parte":
        partes.append(f"parte \"{c.nome_parte}\"")
    else:
        partes.append(", ".join(f"{k}={v}" for k, v in sorted(c.filtros.items())))
    if c.sigla_tribunal and c.tipo != "livre":
        partes.append(f"tribunal {c.sigla_tribunal}")
    if c.meio and c.tipo != "livre":
        partes.append("só editais" if c.meio == "E" else "só Diário")
    if c.texto and c.tipo != "livre":
        partes.append(f"texto contendo \"{c.texto}\"")
    if c.desde or c.ate:
        partes.append(f"de {data_br(c.desde)} a {data_br(c.ate)}")
    elif c.tipo == "processo":
        partes.append("todas as datas")
    return "; ".join(partes)


def _situacao(c: Comunicacao) -> str:
    if c.ativa:
        return "ativa"
    return "**cancelada**" + (f" ({_celula(c.motivo_cancelamento)})" if c.motivo_cancelamento else "")


def _cabecalho(consulta: ConsultaDJEN, meta: dict[str, Any], processos: list[ProcessoDJEN]) -> list[str]:
    djen = meta.get("djen") or {}
    n_com = sum(len(p.comunicacoes) for p in processos)
    linhas = [
        f"# DJEN — consulta por {TIPOS[consulta.tipo]}",
        f"**Filtros:** {descrever_consulta(consulta)}  ",
        f"**Consulta ao DJEN em:** {para_brasilia(djen.get('coletado_em'))}"
        + (" (resultado do cache)" if djen.get("do_cache") else "") + "  ",
        f"**Comunicações:** {inteiro(n_com)} em {inteiro(len(processos))} processo(s)  |  "
        f"**Informadas pela API:** {inteiro(djen.get('count'))}  |  **Requisições ao DJEN:** {inteiro(djen.get('requisicoes'))}",
        "",
    ]
    for aviso in djen.get("avisos") or []:
        linhas.append(f"> **Aviso:** {aviso}")
    if consulta.tipo == "parte":
        linhas.append(f"> **Aviso:** {AVISO_HOMONIMOS}")
    if djen.get("avisos") or consulta.tipo == "parte":
        linhas.append("")
    return linhas


def render_resumo_sem_ia(consulta: ConsultaDJEN, processos: list[ProcessoDJEN], meta: dict[str, Any]) -> str:
    """Lista das publicações como vieram do DJEN, sem interpretação (`--sem-ia`)."""
    linhas = _cabecalho(consulta, meta, processos)
    linhas += ["> Sem interpretação por IA (`--sem-ia`): publicações organizadas por processo, como vieram do DJEN.", ""]
    if not processos:
        linhas += ["## Nada publicado", "", "Nenhuma comunicação encontrada com esses filtros no período consultado.", ""]
    else:
        linhas += ["## Processos", "",
                   "| Processo | Tribunal | Órgão | Classe | Comunicações | Última publicação | Último documento |",
                   "|---|---|---|---|---|---|---|"]
        for p in processos:
            r = p.resumo()
            canc = f" ({r['canceladas']} cancelada{'s' if r['canceladas'] > 1 else ''})" if r["canceladas"] else ""
            linhas.append(f"| {p.numero_formatado} | {_celula(p.tribunal)} | {_celula(p.orgao)} | {_celula(p.classe)} | "
                          f"{r['comunicacoes']}{canc} | {data_br(r['ultima_data'])} | {_celula(r['ultimo_documento'])} |")
        linhas.append("")
        for p in processos:
            linhas += _secao_processo(p)
    linhas += ["---", AVISO_FINAL + f" *Custo: {usd(meta.get('custo_total_usd'))} (DJEN gratuito; sem IA).*", ""]
    return "\n".join(linhas)


def _secao_processo(p: ProcessoDJEN) -> list[str]:
    linhas = [f"## Processo {p.numero_formatado} — {p.tribunal or '?'}",
              f"**Órgão:** {_celula(p.orgao)}  |  **Classe:** {_celula(p.classe)}", ""]
    if p.partes:
        linhas.append("**Partes:** " + "; ".join(f"{x.nome} (polo {x.polo or '?'})" for x in p.partes) + "  ")
    if p.advogados:
        linhas.append("**Advogados:** " + "; ".join(
            f"{a.nome}" + (f" (OAB {a.oab}/{a.uf})" if a.oab else "") for a in p.advogados))
    linhas += ["", "| Data | Tipo | Documento | Meio | Situação | Documento no tribunal | Certidão |",
               "|---|---|---|---|---|---|---|"]
    for c in reversed(p.comunicacoes):  # mais recente primeiro na tabela
        link = f"[abrir]({c.link})" if c.link else "-"
        cert = f"[certidão]({c.url_certidao})" if c.url_certidao else "-"
        linhas.append(f"| {data_br(c.data_disponibilizacao)} | {_celula(c.tipo_comunicacao)} | {_celula(c.tipo_documento)} | "
                      f"{c.meio or '-'} | {_situacao(c)} | {link} | {cert} |")
    linhas.append("")
    for c in reversed(p.comunicacoes):
        texto = c.texto if len(c.texto) <= MAX_TEXTO_SEM_IA else c.texto[:MAX_TEXTO_SEM_IA].rstrip() + " […] (texto completo em `fonte.json`)"
        linhas += [f"### {data_br(c.data_disponibilizacao)} — {_celula(c.tipo_documento)} (id {c.id})"
                   + (" — CANCELADA" if not c.ativa else ""), ""]
        linhas += ["> " + (linha if linha else "") for linha in texto.split("\n")]
        linhas.append("")
    return linhas


def render_falha_fonte(consulta: ConsultaDJEN, meta: dict[str, Any], erro: str) -> str:
    return "\n".join([
        f"# DJEN — consulta por {TIPOS[consulta.tipo]}: não concluída",
        f"**Filtros:** {descrever_consulta(consulta)}  ",
        f"**Tentativa em:** {para_brasilia(meta.get('gerado_em'))}",
        "",
        "## O que aconteceu",
        "",
        f"Não foi possível consultar o DJEN: {erro}",
        "",
        "Nada foi interpretado. Tente de novo em alguns minutos; se o erro for de limite de requisições, "
        "espere pelo menos 1 minuto.",
        "",
        "---",
        AVISO_FINAL,
        "",
    ])


__all__ = ["AVISO_HOMONIMOS", "data_br", "descrever_consulta", "render_falha_fonte", "render_resumo_sem_ia"]
