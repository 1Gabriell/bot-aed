"""Renderização das consultas ao DJEN (SISTEMA_DJEN.md, seção 7).

- `resumo.md` sem interpretação (`--sem-ia`) e relatório de falha da fonte (Fase 7);
- `relatorio.md` de um processo interpretado pela IA (7.3), relatório de erro de um processo e
  `resumo.md` das consultas por OAB/parte/livre (Fase 8).
Datas exibidas em DD/MM/AAAA; horários em Brasília.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.fontes.djen.consulta import ConsultaDJEN
from app.fontes.djen.modelos import Comunicacao, ProcessoDJEN
from app.ia.schema_djen import ItemComunicacao, RelatorioDJEN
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


def render_resumo_sem_ia(consulta: ConsultaDJEN, processos: list[ProcessoDJEN], meta: dict[str, Any],
                         nota_sem_ia: bool = True) -> str:
    """Lista das publicações como vieram do DJEN, sem interpretação (`--sem-ia`). Com 0 processos,
    é o relatório "nada publicado" (também usado com IA, com `nota_sem_ia=False`)."""
    linhas = _cabecalho(consulta, meta, processos)
    if nota_sem_ia:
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


ATOS_LEGIVEIS = {
    "despacho": "Despacho", "decisao_interlocutoria": "Decisão interlocutória", "sentenca": "Sentença",
    "acordao": "Acórdão", "intimacao_generica": "Intimação", "citacao": "Citação", "edital": "Edital",
    "audiencia": "Audiência", "outro": "Outro",
}
NAO_CONFERIDO = " *(não conferido na publicação)*"
AVISO_PRAZOS = (
    "*Gerado automaticamente a partir das publicações do DJEN na data da consulta. Não substitui a "
    "leitura integral das publicações nem o controle de prazos do escritório: as datas-limite NÃO foram "
    "calculadas (dependem de dias úteis e feriados do tribunal).*"
)
UNIDADES = {"dias": ("dia", "dias"), "horas": ("hora", "horas"), "meses": ("mês", "meses")}
TIPOS_PRAZO = {"uteis": "úteis", "corridos": "corridos", None: "tipo não informado"}


def _data_ia(s: str | None) -> date | None:
    from app.ia.tarefas.djen_processo import ler_data

    return ler_data(s)


def data_ia_br(s: str | None) -> str:
    """Data vinda da IA (AAAA-MM-DD, DD/MM/AAAA ou por extenso) em DD/MM/AAAA; se não der, como veio."""
    d = _data_ia(s)
    return data_br(d) if d else _celula(s)


def texto_ultimo_ato(u: Any) -> str:
    """'DD/MM/AAAA — descrição', com a data de publicação da fonte e, se diferente, a data do ato."""
    pub, ato = _data_ia(u.data_publicacao), _data_ia(u.data)
    if pub and ato and ato != pub:
        quando = f"publicado em {data_br(pub)} (ato de {data_br(ato)})"
    else:
        quando = data_br(pub) if pub else data_ia_br(u.data)
    return f"{quando} — {u.descricao}"


def _nc(ok: bool | None) -> str:
    return NAO_CONFERIDO if ok is False else ""


def _prazo_txt(item: ItemComunicacao) -> str:
    if not item.prazo:
        return ""
    p = item.prazo
    sing, plur = UNIDADES[p.unidade]
    unidade = sing if p.quantidade == 1 else plur
    return f"*Prazo no texto: {p.quantidade_texto} {unidade} ({TIPOS_PRAZO[p.tipo]}).*" + _nc(item.prazo_verificado)


def _cabecalho_processo(p: ProcessoDJEN, meta: dict[str, Any]) -> list[str]:
    prep = (meta.get("ia") or {}).get("preparacao") or {}
    total = len(p.comunicacoes)
    enviados = set(prep.get("ids_enviados") or [c.id for c in p.comunicacoes])
    ativas_enviadas = sum(1 for c in p.comunicacoes if c.ativa and c.id in enviados)
    canc = len(p.canceladas)
    analisadas = f"{ativas_enviadas} de {total}"
    extras = []
    if canc:
        extras.append(f"{canc} cancelada{'s' if canc > 1 else ''}")
    if prep.get("omitidas"):
        extras.append(f"{prep['omitidas']} mais antiga{'s' if prep['omitidas'] > 1 else ''} omitida{'s' if prep['omitidas'] > 1 else ''} por tamanho")
    return [
        f"# Processo {p.numero_formatado} — {p.tribunal or '?'}",
        f"**Órgão:** {_celula(p.orgao)}  |  **Classe:** {_celula(p.classe)}  ",
        f"**Consulta ao DJEN em:** {para_brasilia((meta.get('djen') or {}).get('coletado_em'))}  |  "
        f"**Comunicações analisadas:** {analisadas}" + (f" ({'; '.join(extras)})" if extras else ""),
        "",
    ]


def render_relatorio_processo(rel: RelatorioDJEN, p: ProcessoDJEN, meta: dict[str, Any]) -> str:
    """`relatorio.md` de um processo (seção 7.3)."""
    por_id = {c.id: c for c in p.comunicacoes}
    linhas = _cabecalho_processo(p, meta)
    linhas += ["## Situação", "", rel.resumo_situacao.strip(), ""]
    if rel.ultimo_ato:
        u = rel.ultimo_ato
        linhas += [f"**Último ato:** {texto_ultimo_ato(u)} (id {u.id}){_nc(u.verificado)}", ""]

    eventos = [i for i in rel.comunicacoes if i.evento_agendado]
    linhas += ["## Próximos eventos", ""]
    if eventos:
        linhas += ["| Data | Hora | Evento | Modalidade | Publicação |", "|---|---|---|---|---|"]
        for i in eventos:
            e = i.evento_agendado
            assert e is not None
            linhas.append(f"| {data_ia_br(e.data)}{_nc(i.evento_verificado)} | {_celula(e.hora)} | {_celula(e.tipo)} | "
                          f"{_celula(e.modalidade)} | {data_ia_br(i.data)} (id {i.id}) |")
    else:
        linhas.append("Nenhuma audiência, sessão ou perícia marcada nas publicações analisadas.")
    linhas.append("")

    prov = [i for i in rel.comunicacoes if i.providencia or i.prazo or i.prazo_legal_sugerido]
    linhas += ["## Providências e prazos mencionados", ""]
    if prov:
        for i in prov:
            dest = f" ({', '.join(i.destinatarios)})" if i.destinatarios else ""
            texto = i.providencia or i.resumo
            linhas.append(f"- **{data_ia_br(i.data)} — {ATOS_LEGIVEIS.get(i.ato, i.ato)}{dest}:** {texto} {_prazo_txt(i)}".rstrip())
            if i.prazo_legal_sugerido:
                s_ = i.prazo_legal_sugerido
                desc = re.sub(r"^\s*sugest[ãa]o\s*:\s*", "", s_.descricao.strip(), flags=re.I).rstrip(". ")
                fund = s_.fundamento.strip().rstrip(". ")
                linhas.append(f"  *Sugestão (não está no texto): {desc}. Fundamento: {fund}.*")
            if i.trecho:
                linhas.append(f"  > \"{_celula(i.trecho)}\"{_nc(i.trecho_verificado)}")
    else:
        linhas.append("Nenhuma providência ou prazo mencionado nas publicações analisadas.")
    linhas.append("")

    linhas += ["## Linha do tempo", "", "| Data | Ato | Resumo | Destinatários | Documento | Certidão |",
               "|---|---|---|---|---|---|"]
    for i in sorted(rel.comunicacoes, key=lambda x: (_data_ia(x.data) or date.min, x.id)):
        c = por_id.get(i.id)
        doc = f"[{_celula(c.tipo_documento)}]({c.link})" if c and c.link else _celula(c.tipo_documento if c else None)
        cert = f"[certidão]({c.url_certidao})" if c and c.url_certidao else "-"
        nc = "" if i.verificado else NAO_CONFERIDO
        linhas.append(f"| {data_ia_br(i.data)} | {ATOS_LEGIVEIS.get(i.ato, i.ato)} | {_celula(i.resumo)}{nc} | "
                      f"{_celula(', '.join(i.destinatarios) or '-')} | {doc} | {cert} |")
    linhas.append("")

    if rel.pontos_de_atencao:
        linhas += ["## Pontos de atenção (indícios)", ""]
        linhas += [f"- {'**relevante:** ' if pa.nivel == 'relevante' else ''}{pa.descricao}" for pa in rel.pontos_de_atencao]
        linhas.append("")
    canc_ia = {c.id: c.motivo for c in rel.comunicacoes_canceladas}
    canc = [c for c in p.comunicacoes if not c.ativa]
    if canc or canc_ia:
        linhas += ["## Comunicações canceladas", ""]
        for c in canc:
            motivo = c.motivo_cancelamento or canc_ia.get(c.id) or "motivo não informado"
            linhas.append(f"- {data_br(c.data_disponibilizacao)} — {_celula(c.tipo_documento)} (id {c.id}): {motivo}. "
                          "Desconsiderada na situação e nas providências.")
        for cid in sorted(set(canc_ia) - {c.id for c in canc}):
            linhas.append(f"- id {cid}: a IA citou como cancelada, mas a publicação está ativa{NAO_CONFERIDO}.")
        linhas.append("")
    limit = _limitacoes(rel, meta, p)
    if limit:
        linhas += ["## Limitações", ""] + [f"- {x}" for x in limit] + [""]
    linhas += ["---", _rodape(meta)]
    return "\n".join(linhas) + "\n"


def _limitacoes(rel: RelatorioDJEN, meta: dict[str, Any], p: ProcessoDJEN | None = None) -> list[str]:
    ia = meta.get("ia") or {}
    out = list(rel.limitacoes)
    prep = ia.get("preparacao") or {}
    if p is not None:
        enviados = set(prep.get("ids_enviados") or [c.id for c in p.comunicacoes])
        listados = {i.id for i in rel.comunicacoes}
        fora = [c for c in p.comunicacoes if c.ativa and c.id in enviados and c.id not in listados]
        if fora:
            out.append(f"{len(fora)} publicação(ões) enviada(s) à IA não aparece(m) na linha do tempo (a IA lista no "
                       f"máximo 15, priorizando as mais recentes); a mais antiga delas é de "
                       f"{data_br(min(c.data_disponibilizacao for c in fora))}. Veja `fonte.json`.")
    if prep.get("omitidas"):
        out.append(f"{prep['omitidas']} comunicação(ões) mais antiga(s) não foram enviadas à IA por tamanho "
                   f"(limite DJEN_MAX_TOKENS_ENTRADA_PROCESSO); veja `fonte.json`.")
    falhas = {k: v for k, v in (ia.get("falhas_verificacao") or {}).items() if v}
    if falhas:
        nomes = {"id": "id inexistente", "trecho": "trecho não localizado", "data": "data diferente da publicação",
                 "evento": "data/hora do evento não localizada", "prazo": "prazo não localizado no texto",
                 "cancelada": "uso de comunicação cancelada", "ultimo_ato": "último ato não conferido"}
        out.append("Conferência automática: " + "; ".join(f"{nomes.get(k, k)}: {v}" for k, v in falhas.items())
                   + ". Os itens marcados como não conferidos devem ser checados na publicação.")
    return out


def _rodape(meta: dict[str, Any]) -> str:
    ia = meta.get("ia") or {}
    toks = (ia.get("tokens_entrada") or 0) + (ia.get("tokens_saida") or 0)
    return (AVISO_PRAZOS + f" *Custo: {usd(meta.get('custo_total_usd'))} (IA {inteiro(toks)} tokens, "
            f"{ia.get('modelo') or '-'}).*\n")


def render_erro_processo(p: ProcessoDJEN, meta: dict[str, Any], titulo: str, explicacao: str) -> str:
    """A IA falhou para este processo: explica e lista as publicações sem interpretação."""
    linhas = _cabecalho_processo(p, meta)
    linhas += [f"## {titulo}", "", explicacao, "", "As publicações abaixo estão sem interpretação.", ""]
    linhas += _secao_processo(p)[3:]
    linhas += ["---", _rodape(meta)]
    return "\n".join(linhas) + "\n"


def render_resumo_consulta(consulta: ConsultaDJEN, linhas_proc: list[dict[str, Any]],
                           nao_analisados: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """`resumo.md` das consultas por OAB/parte/livre: uma linha por processo e o total."""
    processos_n = len(linhas_proc) + len(nao_analisados)
    linhas = _cabecalho(consulta, meta, [])
    linhas[3] = (f"**Comunicações:** {inteiro(meta.get('comunicacoes'))} em {inteiro(processos_n)} processo(s)  |  "
                 f"**Informadas pela API:** {inteiro((meta.get('djen') or {}).get('count'))}  |  "
                 f"**Requisições ao DJEN:** {inteiro((meta.get('djen') or {}).get('requisicoes'))}")
    if not linhas_proc and not nao_analisados:
        linhas += ["## Nada publicado", "", "Nenhuma comunicação encontrada com esses filtros no período consultado.", ""]
    else:
        linhas += ["## Processos", "",
                   "| Processo | Tribunal | Último ato | Eventos agendados | Prazos mencionados | Análise | Custo |",
                   "|---|---|---|---|---|---|---|"]
        for lp in linhas_proc:
            link = f"[{lp['numero']}]({lp['relatorio']})" if lp.get("relatorio") else lp["numero"]
            linhas.append(f"| {link} | {_celula(lp.get('tribunal'))} | {_celula(lp.get('ultimo_ato'))} | "
                          f"{_celula(lp.get('eventos') or '-')} | {_celula(lp.get('prazos') or '-')} | "
                          f"{_celula(lp.get('status'))} | {usd(lp.get('custo_usd'))} |")
        linhas.append("")
        if nao_analisados:
            linhas += ["## Não analisados", ""]
            linhas += [f"- {x['numero']} ({x.get('tribunal') or '?'}), última publicação em {data_br(x.get('ultima_data'))}: "
                       f"{x['motivo']}" for x in nao_analisados]
            linhas.append("")
    ia = meta.get("ia") or {}
    linhas += [
        "## Custos", "",
        f"- Total da consulta: {usd(meta.get('custo_total_usd'))} (DJEN gratuito)",
        f"- Processos analisados pela IA: {inteiro(ia.get('processos_analisados'))}; custo médio por processo: "
        f"{usd(ia.get('custo_medio_por_processo_usd'))} (via API sem cache: {usd(ia.get('custo_medio_api_sem_cache_usd'))})",
        "", "---", AVISO_PRAZOS, "",
    ]
    return "\n".join(linhas)


__all__ = ["AVISO_HOMONIMOS", "data_br", "descrever_consulta", "render_erro_processo", "render_falha_fonte",
           "render_relatorio_processo", "render_resumo_consulta", "render_resumo_sem_ia"]
