"""Subagente jurídico: monta a entrada, chama o backend, valida o JSON e confere os trechos
(SISTEMA.md, seções 7.2 a 7.4)."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.ia.backends import BackendIA, ErroIA, RespostaIA
from app.ia.schema import RelatorioIA

INSTRUCAO_FINAL = "Extraia as informações conforme as regras e responda só com o JSON."


# ---------- tamanho da entrada (7.4) ----------

@dataclass(frozen=True)
class ConteudoPreparado:
    texto: str
    parcial: bool
    pct_analisado: float  # 0-100, em caracteres
    caracteres_total: int
    caracteres_analisados: int
    tokens_estimados_total: int
    tokens_estimados_analisados: int


def estimar_tokens(texto: str, caracteres_por_token: float = 1.5) -> int:
    return int(len(texto) / caracteres_por_token + 0.999)


def preparar_conteudo(conteudo: str, max_tokens: int, caracteres_por_token: float = 1.5) -> ConteudoPreparado:
    """Corta o conteúdo em fim de parágrafo se passar de `max_tokens` estimados."""
    total = len(conteudo)
    tokens_total = estimar_tokens(conteudo, caracteres_por_token)
    max_chars = int(max_tokens * caracteres_por_token)
    if total <= max_chars:
        return ConteudoPreparado(conteudo, False, 100.0, total, total, tokens_total, tokens_total)
    corte = conteudo.rfind("\n\n", 0, max_chars + 1)
    if corte < max_chars // 2:
        corte = conteudo.rfind("\n", 0, max_chars + 1)
    if corte < max_chars // 2:
        corte = max_chars
    texto = conteudo[:corte].rstrip()
    return ConteudoPreparado(
        texto=texto,
        parcial=True,
        pct_analisado=round(100 * len(texto) / total, 1),
        caracteres_total=total,
        caracteres_analisados=len(texto),
        tokens_estimados_total=tokens_total,
        tokens_estimados_analisados=estimar_tokens(texto, caracteres_por_token),
    )


def montar_mensagem(url_final: str, titulo: str | None, coletado_em: str, c: ConteudoPreparado) -> str:
    parcial = f"sim, {c.pct_analisado:.0f}% do total".replace(".", ",") if c.parcial else "não"
    return (
        f"URL: {url_final}\n"
        f"Título informado pelo extrator: {titulo or '(sem título)'}\n"
        f"Data da coleta: {coletado_em}\n"
        f"Conteúdo parcial: {parcial}\n"
        f"\n<pagina>\n{c.texto}\n</pagina>\n\n"
        f"{INSTRUCAO_FINAL}"
    )


def carregar_prompt(pasta: Path, versao: str) -> str:
    return (Path(pasta) / f"{versao}.md").read_text(encoding="utf-8")


# ---------- parse e validação (7.3) ----------

_RE_CERCA = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?\s*```\s*$", re.S)


def extrair_json(texto: str) -> str:
    """Remove cercas de código; se houver texto em volta, pega do primeiro `{` ao último `}`."""
    t = texto.strip()
    m = _RE_CERCA.match(t)
    if m:
        t = m.group(1).strip()
    if not t.startswith("{"):
        i, j = t.find("{"), t.rfind("}")
        if i != -1 and j > i:
            t = t[i : j + 1]
    return t


def validar_resposta(texto: str) -> RelatorioIA:
    """Levanta `ValueError` (JSON inválido) ou `ValidationError` (formato errado)."""
    dados = json.loads(extrair_json(texto))
    if not isinstance(dados, dict):
        raise ValueError("a resposta não é um objeto JSON")
    return RelatorioIA.model_validate(dados)


def _descrever_erro(e: Exception) -> str:
    if isinstance(e, ValidationError):
        partes = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()[:8]]
        return "; ".join(partes)
    return str(e)[:500]


def mensagem_de_correcao(user: str, resposta_anterior: str, erro: str) -> str:
    """Nova tentativa: mesma entrada + resposta anterior + erro. A instrução fica na última linha."""
    corpo = user[: -len(INSTRUCAO_FINAL)].rstrip() if user.endswith(INSTRUCAO_FINAL) else user
    return (
        f"{corpo}\n\n<resposta_anterior>\n{resposta_anterior[:4000]}\n</resposta_anterior>\n"
        f"<erro_de_validacao>\n{erro}\n</erro_de_validacao>\n\n"
        "Sua resposta anterior não seguiu o formato. Corrija e responda APENAS com o objeto JSON "
        "válido no formato pedido, sem texto antes ou depois."
    )


# ---------- antialucinação (7.3) ----------

_ASPAS = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "´": "'",
                        "–": "-", "—": "-", " ": " "})
_RE_IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_RE_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_RE_MARCAS = re.compile(r"[*_`#>|]+")
_RE_ESP = re.compile(r"\s+")
_RE_RETICENCIAS = re.compile(r"\s*(?:\.\.\.|…|\[\.\.\.\]|\(\.\.\.\))\s*")


def normalizar_simples(t: str) -> str:
    """Só Unicode NFC, aspas/travessões uniformes, espaços colapsados e sem caixa (cópia literal)."""
    t = unicodedata.normalize("NFC", t).translate(_ASPAS)
    return _RE_ESP.sub(" ", t).strip().casefold()


def normalizar_texto(t: str) -> str:
    """Normalização usada na conferência dos trechos: Unicode NFC, aspas e travessões
    uniformes, links trocados pelo texto, sem marcação markdown, espaços colapsados, sem caixa."""
    t = unicodedata.normalize("NFC", t).translate(_ASPAS)
    t = _RE_IMG.sub(" ", t)
    t = _RE_LINK.sub(r"\1", t)
    t = _RE_MARCAS.sub(" ", t)
    return _RE_ESP.sub(" ", t).strip().casefold()


def _partes_em_ordem(partes: list[str], fonte: str) -> bool:
    partes = [p for p in partes if p]
    if not partes:
        return False
    pos = 0
    for p in partes:
        i = fonte.find(p, pos)
        if i == -1:
            return False
        pos = i + len(p)
    return True


def trecho_existe(trecho: str, fonte_normalizada: str, fonte_simples: str | None = None) -> bool:
    """O trecho aparece na fonte? Aceita a cópia sem markdown (`fonte_normalizada`), a cópia
    literal (`fonte_simples`, só espaços/aspas normalizados) ou a literal ignorando todos os
    espaços. Trechos com reticências são conferidos por partes, em ordem."""
    t = (trecho or "").strip().strip('"').strip("'")
    pedacos = _RE_RETICENCIAS.split(t)
    if _partes_em_ordem([normalizar_texto(p) for p in pedacos], fonte_normalizada):
        return True
    if fonte_simples is None:
        return False
    if _partes_em_ordem([normalizar_simples(p) for p in pedacos], fonte_simples):
        return True
    # Sem nenhum espaço: páginas com palavras quebradas ("ante  riores", "I  I -")
    return _partes_em_ordem([normalizar_simples(p).replace(" ", "") for p in pedacos], fonte_simples.replace(" ", ""))


def verificar_trechos(relatorio: RelatorioIA, fonte: str) -> int:
    """Marca `trecho_verificado` em cada informação. Devolve quantos não foram localizados."""
    fonte_n = normalizar_texto(fonte)
    fonte_s = normalizar_simples(fonte)
    falhas = 0
    for info in relatorio.informacoes_uteis:
        info.trecho_verificado = trecho_existe(info.trecho, fonte_n, fonte_s)
        falhas += not info.trecho_verificado
    return falhas


# ---------- orquestração ----------

class ResultadoSubagente(BaseModel):
    status: Literal["ok", "erro_formato"]
    relatorio: RelatorioIA | None = None
    respostas: list[RespostaIA]
    tentativas: int
    erros_validacao: list[str] = []
    resposta_bruta: str | None = None  # só quando terminou em erro de formato
    trechos_nao_verificados: int = 0
    parcial: bool
    pct_analisado: float
    tokens_estimados_entrada: int
    modelo: str
    backend: str
    versao_prompt: str

    @property
    def custo_usd(self) -> float:
        return sum(r.custo_usd for r in self.respostas)

    @property
    def custo_api_sem_cache_usd(self) -> float:
        return sum(r.custo_api_sem_cache_usd for r in self.respostas)


async def analisar_conteudo(
    backend: BackendIA,
    *,
    system: str,
    versao_prompt: str,
    modelo: str,
    url_final: str,
    titulo: str | None,
    coletado_em: str,
    conteudo: str,
    max_tokens_entrada: int,
    caracteres_por_token: float = 1.5,
) -> ResultadoSubagente:
    """Chama a IA (com no máximo 1 nova tentativa por erro de formato). `ErroIA` é repassado."""
    prep = preparar_conteudo(conteudo, max_tokens_entrada, caracteres_por_token)
    user = montar_mensagem(url_final, titulo, coletado_em, prep)
    respostas: list[RespostaIA] = []
    erros: list[str] = []
    mensagem = user
    for tentativa in (1, 2):
        r = await backend.gerar(system, mensagem, modelo)
        respostas.append(r)
        try:
            rel = validar_resposta(r.texto)
        except (ValueError, ValidationError) as e:
            erros.append(_descrever_erro(e))
            mensagem = mensagem_de_correcao(user, r.texto, erros[-1])
            continue
        falhas = verificar_trechos(rel, prep.texto)
        return ResultadoSubagente(
            status="ok", relatorio=rel, respostas=respostas, tentativas=tentativa, erros_validacao=erros,
            trechos_nao_verificados=falhas, parcial=prep.parcial, pct_analisado=prep.pct_analisado,
            tokens_estimados_entrada=estimar_tokens(user, caracteres_por_token),
            modelo=respostas[-1].modelo, backend=respostas[-1].backend, versao_prompt=versao_prompt,
        )
    return ResultadoSubagente(
        status="erro_formato", respostas=respostas, tentativas=2, erros_validacao=erros,
        resposta_bruta="\n\n----- nova tentativa -----\n\n".join(r.texto for r in respostas),
        parcial=prep.parcial, pct_analisado=prep.pct_analisado,
        tokens_estimados_entrada=estimar_tokens(user, caracteres_por_token),
        modelo=respostas[-1].modelo, backend=respostas[-1].backend, versao_prompt=versao_prompt,
    )


__all__ = [
    "ConteudoPreparado", "ErroIA", "ResultadoSubagente", "analisar_conteudo", "carregar_prompt",
    "estimar_tokens", "extrair_json", "montar_mensagem", "normalizar_texto", "preparar_conteudo",
    "trecho_existe", "validar_resposta", "verificar_trechos",
]
