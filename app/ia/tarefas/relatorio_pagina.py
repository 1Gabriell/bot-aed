"""Tarefa de IA `relatorio_pagina`: o subagente jurídico das páginas web (SISTEMA.md, 7.2 a 7.4).

Monta a mensagem (com corte por tamanho), define o formato da resposta (`RelatorioIA`) e confere
os trechos citados contra o texto enviado à IA. A chamada, a validação e a nova tentativa ficam
no motor (`app/ia/motor.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.ia.backends import BackendIA, RespostaIA
from app.ia.modelos import ModeloResolvido
from app.ia.motor import estimar_tokens, executar_tarefa, validar_json
from app.ia.schema import RelatorioIA
from app.ia.tarefas.base import Preparacao, Verificacao
from app.ia.verificacao import FonteConferivel

NOME = "relatorio_pagina"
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


def validar_resposta(texto: str) -> RelatorioIA:
    """Levanta `ValueError` (JSON inválido) ou `ValidationError` (formato errado)."""
    return validar_json(texto, RelatorioIA)


def verificar_trechos(relatorio: RelatorioIA, fonte: str) -> int:
    """Marca `trecho_verificado` em cada informação. Devolve quantos não foram localizados."""
    f = FonteConferivel(fonte)
    falhas = 0
    for info in relatorio.informacoes_uteis:
        info.trecho_verificado = f.contem(info.trecho)
        falhas += not info.trecho_verificado
    return falhas


# ---------- a tarefa ----------

@dataclass(frozen=True)
class EntradaPagina:
    url_final: str
    titulo: str | None
    coletado_em: str
    conteudo: str
    max_tokens_entrada: int
    caracteres_por_token: float = 1.5


class TarefaRelatorioPagina:
    nome = NOME
    schema = RelatorioIA
    instrucao_final = INSTRUCAO_FINAL

    def montar_mensagem(self, entrada: EntradaPagina) -> tuple[str, Preparacao]:
        c = preparar_conteudo(entrada.conteudo, entrada.max_tokens_entrada, entrada.caracteres_por_token)
        user = montar_mensagem(entrada.url_final, entrada.titulo, entrada.coletado_em, c)
        detalhes = {
            "caracteres_total": c.caracteres_total, "caracteres_analisados": c.caracteres_analisados,
            "tokens_estimados_total": c.tokens_estimados_total,
            "tokens_estimados_analisados": c.tokens_estimados_analisados,
        }
        return user, Preparacao(texto_fonte=c.texto, parcial=c.parcial, pct_analisado=c.pct_analisado,
                                detalhes=detalhes)

    def verificar(self, resposta: RelatorioIA, entrada: EntradaPagina, preparacao: Preparacao) -> Verificacao:
        # Conferência contra o texto enviado à IA (já cortado), como antes da Fase 6 (D-048).
        return Verificacao({"trecho": verificar_trechos(resposta, preparacao.texto_fonte)})


# ---------- resultado no formato antigo (compatibilidade com pipeline e testes) ----------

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
    modelo: str | ModeloResolvido,
    url_final: str,
    titulo: str | None,
    coletado_em: str,
    conteudo: str,
    max_tokens_entrada: int,
    caracteres_por_token: float = 1.5,
) -> ResultadoSubagente:
    """Chama a IA (com no máximo 1 nova tentativa por erro de formato). `ErroIA` é repassado."""
    if isinstance(modelo, str):
        modelo = ModeloResolvido(
            apelido=None, provedor=getattr(backend, "provedor", "?"), modelo=modelo,
            backend=getattr(backend, "nome", "?"), max_tokens_saida=None, versao_prompt=versao_prompt,
        )
    entrada = EntradaPagina(url_final, titulo, coletado_em, conteudo, max_tokens_entrada, caracteres_por_token)
    r = await executar_tarefa(backend, TarefaRelatorioPagina(), entrada, modelo, system,
                              caracteres_por_token=caracteres_por_token)
    return ResultadoSubagente(
        status=r.status, relatorio=r.resposta, respostas=r.respostas, tentativas=r.tentativas,
        erros_validacao=r.erros_validacao, resposta_bruta=r.resposta_bruta,
        trechos_nao_verificados=r.falhas_verificacao.get("trecho", 0), parcial=r.parcial,
        pct_analisado=r.pct_analisado, tokens_estimados_entrada=r.tokens_estimados_entrada,
        modelo=r.modelo, backend=r.backend, versao_prompt=versao_prompt,
    )
