"""Tarefa de IA `djen_processo`: situação de UM processo a partir das comunicações do DJEN
(SISTEMA_DJEN.md, seção 6; D-046, D-053).

Mensagem com as comunicações entre tags `<comunicacao>` (as mais antigas são omitidas, inteiras,
se passar do limite) e conferência de id, trecho, data, evento, prazo e uso de comunicação
cancelada contra a comunicação de origem.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from app.djen.modelos import Comunicacao, ProcessoDJEN
from app.djen.schema import ItemComunicacao, RelatorioDJEN
from app.nucleo.ia.motor import estimar_tokens
from app.nucleo.ia.tarefa import Preparacao, Verificacao
from app.nucleo.ia.verificacao import FonteConferivel

NOME = "djen_processo"
INSTRUCAO_FINAL = "Analise conforme as regras e responda só com o JSON."
TIPOS_FALHA = ("id", "trecho", "data", "evento", "prazo", "cancelada", "ultimo_ato")

MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
EXTENSO = {
    1: ["um", "uma"], 2: ["dois", "duas"], 3: ["tres"], 4: ["quatro"], 5: ["cinco"], 6: ["seis"], 7: ["sete"],
    8: ["oito"], 9: ["nove"], 10: ["dez"], 11: ["onze"], 12: ["doze"], 13: ["treze"], 14: ["quatorze", "catorze"],
    15: ["quinze"], 16: ["dezesseis"], 17: ["dezessete"], 18: ["dezoito"], 19: ["dezenove"], 20: ["vinte"],
    30: ["trinta"],
}
for _n in range(21, 30):
    EXTENSO[_n] = [f"vinte e {u}" for u in EXTENSO[_n - 20]]
JANELA_PRAZO = 60
_RE_PALAVRA_PRAZO = re.compile(r"prazo|dia|hora|mes")


# ---------- entrada ----------

@dataclass(frozen=True)
class EntradaProcesso:
    processo: ProcessoDJEN
    consultado_em: str  # ISO 8601 UTC
    max_tokens_entrada: int = 60_000
    caracteres_por_token: float = 1.5


def _attr(v: object) -> str:
    return str(v if v is not None else "").replace('"', "'").replace("\n", " ")


def bloco_comunicacao(c: Comunicacao) -> str:
    cab = (f'<comunicacao id="{c.id}" data="{c.data_disponibilizacao.isoformat()}" tipo="{_attr(c.tipo_comunicacao)}" '
           f'documento="{_attr(c.tipo_documento)}" meio="{_attr(c.meio)}" ativa="{"sim" if c.ativa else "não"}">')
    linhas = [cab]
    if c.partes:
        linhas.append("Partes: " + "; ".join(f"{p.nome} (polo {p.polo or '?'})" for p in c.partes))
    if c.advogados:
        linhas.append("Advogados: " + "; ".join(
            a.nome + (f" (OAB {a.oab}/{a.uf})" if a.oab else "") for a in c.advogados))
    if not c.ativa and c.motivo_cancelamento:
        linhas.append(f"Motivo do cancelamento: {c.motivo_cancelamento}")
    linhas += [c.texto, "</comunicacao>"]
    return "\n".join(linhas)


def _cabecalho(p: ProcessoDJEN, consultado_em: str, enviadas: int, total: int) -> str:
    return (f"Processo: {p.numero_formatado}   Tribunal: {p.tribunal or '-'}   Órgão: {p.orgao or '-'}   "
            f"Classe: {p.classe or '-'}\n"
            f"Consulta feita em: {consultado_em}   Comunicações enviadas: {enviadas} de {total}   "
            f"(mais antigas omitidas: {'sim' if enviadas < total else 'não'})")


def montar_mensagem(e: EntradaProcesso) -> tuple[str, list[Comunicacao]]:
    """Mensagem do usuário (seção 6.1) e as comunicações enviadas, em ordem cronológica.
    Se passar do limite, omite as mais antigas inteiras; a mais recente entra sempre."""
    todas = sorted(e.processo.comunicacoes, key=lambda c: (c.data_disponibilizacao, c.id))
    total = len(todas)
    blocos = {c.id: bloco_comunicacao(c) for c in todas}
    fixo = len(_cabecalho(e.processo, e.consultado_em, total, total)) + len(INSTRUCAO_FINAL) + 8
    max_chars = int(e.max_tokens_entrada * e.caracteres_por_token)
    escolhidas: list[Comunicacao] = []
    usado = fixo
    for c in reversed(todas):
        tam = len(blocos[c.id]) + 2
        if escolhidas and usado + tam > max_chars:
            break
        escolhidas.append(c)
        usado += tam
    escolhidas.reverse()
    corpo = "\n\n".join(blocos[c.id] for c in escolhidas)
    user = f"{_cabecalho(e.processo, e.consultado_em, len(escolhidas), total)}\n\n{corpo}\n\n{INSTRUCAO_FINAL}"
    return user, escolhidas


# ---------- conferência (6.3) ----------

def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", t).casefold()


def ler_data(s: str | None) -> date | None:
    """Aceita AAAA-MM-DD, DD/MM/AAAA, DD.MM.AAAA, DD-MM-AAAA e '20 de janeiro de 2027'."""
    if not s:
        return None
    t = _norm(s)
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", t)
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
        m = re.search(r"(\d{1,2})(?:º|o)?\s*(?:de\s+)?([a-z]+)\s*(?:de\s+)?(\d{4})", t)
        if m and m[2] in MESES:
            return date(int(m[3]), MESES.index(m[2]) + 1, int(m[1]))
    except ValueError:
        return None
    return None


def data_no_texto(d: date, texto_norm: str) -> bool:
    numerica = rf"(?<!\d)0?{d.day}[/.]0?{d.month}[/.]{d.year}(?!\d)"
    # "5 de abril de 2027", "5º de abril", "dia 5 (cinco) de abril de 2027" (Fase 9, D-054)
    extenso = (rf"(?<!\d)0?{d.day}(?:º|o)?\s*(?:\(\s*[a-z ]{{2,30}}\s*\)\s*)?(?:de\s+)?{MESES[d.month - 1]}"
               rf"\s*(?:de\s+)?{d.year}(?!\d)")
    return bool(re.search(numerica, texto_norm) or re.search(extenso, texto_norm))


def ler_hora(s: str | None) -> tuple[int, int] | None:
    m = re.search(r"(\d{1,2})\s*(?::|h)\s*(\d{2})?", _norm(s or ""))
    if not m:
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    return (h, mi) if h < 24 and mi < 60 else None


def hora_no_texto(h: int, mi: int, texto_norm: str) -> bool:
    padrao = rf"(?<!\d)0?{h}\s*(?::|h)\s*{mi:02d}(?!\d)"
    if mi == 0:
        padrao += rf"|(?<!\d)0?{h}\s*(?:h|horas)(?![\d:])"
    return bool(re.search(padrao, texto_norm))


def prazo_no_texto(quantidade: float, texto_norm: str) -> bool:
    if not float(quantidade).is_integer():
        return False
    q = int(quantidade)
    formas = [rf"(?<!\d){q}(?!\d)"] + [rf"\b{re.escape(x)}\b" for x in EXTENSO.get(q, [])]
    for forma in formas:
        for m in re.finditer(forma, texto_norm):
            janela = texto_norm[max(0, m.start() - JANELA_PRAZO): m.end() + JANELA_PRAZO]
            if _RE_PALAVRA_PRAZO.search(janela):
                return True
    return False


def _mesma_data(s: str, d: date) -> bool:
    return ler_data(s) == d


def verificar_relatorio(rel: RelatorioDJEN, enviadas: list[Comunicacao]) -> Verificacao:
    por_id = {c.id: c for c in enviadas}
    fontes: dict[int, FonteConferivel] = {}
    normas: dict[int, str] = {}
    ver = Verificacao({t: 0 for t in TIPOS_FALHA})

    def fonte(c: Comunicacao) -> FonteConferivel:
        if c.id not in fontes:
            fontes[c.id] = FonteConferivel(c.texto)
        return fontes[c.id]

    def norm(c: Comunicacao) -> str:
        if c.id not in normas:
            normas[c.id] = _norm(c.texto)
        return normas[c.id]

    for item in rel.comunicacoes:
        _verificar_item(item, por_id.get(item.id), fonte, norm, ver)
    if rel.ultimo_ato is not None:
        c = por_id.get(rel.ultimo_ato.id)
        # Aceita a data de publicação ou a data do ato citada no texto daquela publicação (D-054);
        # o relatório mostra sempre a data de publicação tirada da fonte.
        d = ler_data(rel.ultimo_ato.data)
        rel.ultimo_ato.data_publicacao = c.data_disponibilizacao.isoformat() if c is not None else None
        rel.ultimo_ato.verificado = c is not None and d is not None and (
            d == c.data_disponibilizacao or data_no_texto(d, norm(c)))
        if not rel.ultimo_ato.verificado:
            ver.somar("ultimo_ato")
    return ver


def _verificar_item(item: ItemComunicacao, c: Comunicacao | None, fonte, norm, ver: Verificacao) -> None:  # type: ignore[no-untyped-def]
    item.id_verificado = c is not None
    if c is None:
        item.trecho_verificado = item.data_verificada = False
        item.evento_verificado = False if item.evento_agendado else None
        item.prazo_verificado = False if item.prazo else None
        ver.somar("id")
        return
    item.trecho_verificado = bool(item.trecho.strip()) and fonte(c).contem(item.trecho)
    item.data_verificada = _mesma_data(item.data, c.data_disponibilizacao)
    if item.evento_agendado:
        d = ler_data(item.evento_agendado.data)
        ok = d is not None and data_no_texto(d, norm(c))
        if ok and item.evento_agendado.hora:
            hm = ler_hora(item.evento_agendado.hora)
            ok = hm is not None and hora_no_texto(*hm, norm(c))
        item.evento_verificado = ok
    if item.prazo:
        item.prazo_verificado = prazo_no_texto(item.prazo.quantidade, norm(c))
    item.cancelada_usada = not c.ativa
    for tipo, ok in (("trecho", item.trecho_verificado), ("data", item.data_verificada),
                     ("evento", item.evento_verificado), ("prazo", item.prazo_verificado)):
        if ok is False:
            ver.somar(tipo)
    if item.cancelada_usada:
        ver.somar("cancelada")


# ---------- a tarefa ----------

class TarefaDjenProcesso:
    nome = NOME
    schema = RelatorioDJEN
    instrucao_final = INSTRUCAO_FINAL

    def montar_mensagem(self, entrada: EntradaProcesso) -> tuple[str, Preparacao]:
        user, enviadas = montar_mensagem(entrada)
        total = len(entrada.processo.comunicacoes)
        omitidas = total - len(enviadas)
        detalhes = {"enviadas": len(enviadas), "total": total, "omitidas": omitidas,
                    "ids_enviados": [c.id for c in enviadas],
                    "tokens_estimados_mensagem": estimar_tokens(user, entrada.caracteres_por_token)}
        return user, Preparacao(texto_fonte="", parcial=omitidas > 0,
                                pct_analisado=round(100 * len(enviadas) / total, 1) if total else 100.0,
                                detalhes=detalhes)

    def verificar(self, resposta: RelatorioDJEN, entrada: EntradaProcesso, preparacao: Preparacao) -> Verificacao:
        ids = set(preparacao.detalhes.get("ids_enviados") or [])
        enviadas = [c for c in entrada.processo.comunicacoes if c.id in ids]
        return verificar_relatorio(resposta, enviadas)


__all__ = ["EntradaProcesso", "INSTRUCAO_FINAL", "NOME", "TIPOS_FALHA", "TarefaDjenProcesso", "bloco_comunicacao",
           "data_no_texto", "hora_no_texto", "ler_data", "ler_hora", "montar_mensagem", "prazo_no_texto",
           "verificar_relatorio"]
