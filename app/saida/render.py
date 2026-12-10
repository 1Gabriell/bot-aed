"""Renderização do relatório para o advogado (SISTEMA.md, seção 8.2).

Recebe o JSON validado e os metadados e produz Markdown. Datas exibidas no horário de Brasília.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.ia.schema import RelatorioIA

try:
    from zoneinfo import ZoneInfo

    BRASILIA: Any = ZoneInfo("America/Sao_Paulo")
except Exception:  # noqa: BLE001 - sem base de fusos: Brasília não tem horário de verão desde 2019
    BRASILIA = timezone(timedelta(hours=-3), "BRT")

TIPOS_FONTE = {
    "orgao_publico": "Órgão público", "legislacao": "Legislação", "empresa_ecommerce": "Empresa (e-commerce)",
    "empresa_institucional": "Empresa (institucional)", "enciclopedia": "Enciclopédia", "noticia": "Notícia",
    "blog_opiniao": "Blog/opinião", "outro": "Outro",
}
RELEVANCIA = {"alta": "Alta", "media": "Média", "baixa": "Baixa", "nenhuma": "Nenhuma"}
CATEGORIAS = {
    "oferta_preco": "Oferta/preço", "condicoes_venda": "Condições de venda", "termos_politicas": "Termos/políticas",
    "prazo": "Prazo", "norma_citada": "Norma citada", "dado_oficial": "Dado oficial", "contato": "Contato",
    "outro": "Outro",
}
NIVEIS = {"indicio": "indício", "relevante": "relevante"}
NAO_ENCONTRADO = "não encontrado na página"
AVISO_FINAL = (
    "*Relatório gerado automaticamente a partir do conteúdo da página na data da coleta. Não é parecer "
    "jurídico. Confira as informações na fonte."
)


def para_brasilia(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(BRASILIA).strftime("%d/%m/%Y %H:%M") + " (horário de Brasília)"


def usd(v: float | None) -> str:
    if v is None:
        return "-"
    casas = 4 if v >= 0.01 else 6
    return f"US$ {v:.{casas}f}".replace(".", ",")


def inteiro(n: int | None) -> str:
    return "-" if n is None else f"{n:,}".replace(",", ".")


def pct(v: float) -> str:
    return f"{v:.1f}".replace(".", ",").removesuffix(",0") + "%"


def _linha_unica(t: str) -> str:
    return " ".join((t or "").split())


def _status_legivel(meta: dict[str, Any]) -> str:
    st = meta.get("status")
    ia = meta.get("ia") or {}
    if st == "parcial":
        return f"parcial ({pct(ia.get('pct_analisado') or 0)} analisado)"
    return {"ok": "completo", "erro_formato": "erro de formato na resposta da IA",
            "falha_extracao": "falha na extração", "erro_ia": "erro na chamada à IA"}.get(st, str(st))


def _rodape(meta: dict[str, Any]) -> str:
    ext = meta.get("extracao") or {}
    ia = meta.get("ia") or {}
    jina = f"Jina {inteiro(ext.get('tokens_jina'))} tokens" + (" do cache" if ext.get("do_cache") else "")
    tokens_ia = (ia.get("tokens_entrada") or 0) + (ia.get("tokens_saida") or 0)
    ia_txt = f"IA {inteiro(tokens_ia)} tokens" if ia.get("modelo") else "IA não chamada"
    return f"{AVISO_FINAL} Custo desta análise: {usd(meta.get('custo_total_usd'))} ({jina}; {ia_txt}).*"


def _cabecalho(titulo: str, meta: dict[str, Any]) -> list[str]:
    return [
        f"# {_linha_unica(titulo)}",
        "",
        f"**Fonte:** {meta.get('url_final') or meta.get('url')}  ",
        f"**Coletado em:** {para_brasilia(meta.get('coletado_em'))}  |  **Status:** {_status_legivel(meta)}  ",
    ]


def render_relatorio(rel: RelatorioIA, meta: dict[str, Any]) -> str:
    L = _cabecalho(rel.titulo or meta.get("titulo") or meta.get("url"), meta)
    L += [
        f"**Tipo de fonte:** {TIPOS_FONTE.get(rel.tipo_fonte, rel.tipo_fonte)}  |  "
        f"**Relevância jurídica:** {RELEVANCIA.get(rel.relevancia_juridica, rel.relevancia_juridica)}",
        "",
    ]
    if meta.get("status") == "parcial":
        ia = meta.get("ia") or {}
        L += [
            f"> **Atenção:** a página é grande e só os primeiros {pct(ia.get('pct_analisado') or 0)} do conteúdo "
            "foram analisados pela IA. Informações do restante da página não aparecem neste relatório.",
            "",
        ]
    L += ["## Resumo", "", rel.resumo.strip(), ""]

    r = rel.responsavel
    L += [
        "## Responsável pelo site",
        "",
        f"- Nome/razão social: {r.nome or NAO_ENCONTRADO}",
        f"- CNPJ: {r.cnpj or NAO_ENCONTRADO}",
        f"- Endereço: {r.endereco or NAO_ENCONTRADO}",
        f"- Contatos: {'; '.join(r.contatos) if r.contatos else NAO_ENCONTRADO}",
        "",
        "## Informações úteis",
        "",
    ]
    if rel.informacoes_uteis:
        for i, info in enumerate(rel.informacoes_uteis, 1):
            L.append(f"{i}. **[{CATEGORIAS.get(info.categoria, info.categoria)}]** {_linha_unica(info.descricao)}")
            if info.trecho.strip():
                nota = "" if info.trecho_verificado is not False else " *(trecho não localizado na página)*"
                L.append(f"   > \"{_linha_unica(info.trecho)}\"{nota}")
    else:
        L.append("Nenhuma informação útil identificada.")
    L += ["", "## Pontos de atenção (indícios para análise)", ""]
    if rel.pontos_de_atencao:
        for p in rel.pontos_de_atencao:
            fund = f" — *fundamento possível: {p.fundamento_possivel}*" if p.fundamento_possivel else ""
            L.append(f"- [{NIVEIS.get(p.nivel, p.nivel)}] {_linha_unica(p.descricao)}{fund}")
    else:
        L.append("Nenhum ponto de atenção identificado.")
    for titulo, itens, vazio in (
        ("Dados pessoais expostos", rel.dados_pessoais_expostos, "Nenhum identificado."),
        ("Datas relevantes", rel.datas_relevantes, "Nenhuma identificada."),
        ("Limitações da extração", _limitacoes(rel, meta), "Nenhuma registrada."),
    ):
        L += ["", f"## {titulo}", ""]
        L += [f"- {_linha_unica(x)}" for x in itens] if itens else [vazio]
    L += ["", "---", "", _rodape(meta), ""]
    return "\n".join(L)


def _limitacoes(rel: RelatorioIA, meta: dict[str, Any]) -> list[str]:
    itens = list(rel.limitacoes)
    n = meta.get("trechos_nao_verificados") or 0
    if n:
        itens.append(f"{n} trecho(s) citado(s) pela IA não foram localizados literalmente na página; confira na fonte.")
    limite = (meta.get("extracao") or {}).get("cortado_no_limite_jina")
    if limite:
        itens.append(f"O extrator (Jina) devolveu {inteiro(limite)} tokens, o limite configurado: a página "
                     "provavelmente foi cortada e o conteúdo pode estar incompleto.")
    aviso = (meta.get("extracao") or {}).get("aviso_jina")
    if aviso:
        itens.append(f"Aviso do extrator: {aviso}")
    return itens


def render_falha_extracao(meta: dict[str, Any]) -> str:
    ext = meta.get("extracao") or {}
    L = _cabecalho(meta.get("titulo") or meta.get("url"), meta)
    L += [
        "",
        "## Não foi possível extrair o conteúdo desta página",
        "",
        f"**Motivo:** {ext.get('motivo_falha') or 'desconhecido'}",
        "",
        "**Tentativas:**",
        "",
    ]
    for i, t in enumerate(ext.get("tentativas") or [], 1):
        var = "padrão" if t.get("variante") == "padrao" else "com shadow DOM + navegador"
        if t.get("erro"):
            L.append(f"{i}. Extração {var}: erro — {t['erro']}")
        else:
            origem = "do cache" if t.get("do_cache") else "nova"
            L.append(f"{i}. Extração {var} ({origem}, {inteiro(t.get('tokens'))} tokens): "
                     f"{t.get('qualidade')} — {t.get('motivo') or 'ok'}")
            if t.get("aviso_jina"):
                L.append(f"   Aviso do extrator: {t['aviso_jina']}")
    L += [
        "",
        "**Sugestão:** abrir a página manualmente no navegador e enviar um print (captura de tela) "
        "ou o texto copiado da página para análise.",
        "",
        "A IA não foi chamada, porque o conteúdo obtido não permite uma análise confiável.",
        "",
        "---",
        "",
        _rodape(meta),
        "",
    ]
    return "\n".join(L)


def render_erro(meta: dict[str, Any], titulo: str, explicacao: str) -> str:
    """Relatório de erro da IA (`erro_formato` ou `erro_ia`): a extração funcionou, a análise não."""
    L = _cabecalho(meta.get("titulo") or meta.get("url"), meta)
    L += [
        "",
        f"## {titulo}",
        "",
        explicacao,
        "",
        "O conteúdo extraído da página está em `conteudo_extraido.md` nesta mesma pasta.",
        "",
        "---",
        "",
        _rodape(meta),
        "",
    ]
    return "\n".join(L)
