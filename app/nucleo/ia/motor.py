"""Motor genérico das tarefas de IA (SISTEMA_DJEN.md, seção 4.3).

`executar_tarefa` chama o backend, extrai e valida o JSON com o `schema` da tarefa, faz no máximo
**1** nova tentativa mostrando o erro de validação, roda a conferência da tarefa e devolve um
`ResultadoTarefa` com as respostas brutas e os custos. `ErroIA` (falha do backend) é repassado.
"""
from __future__ import annotations

import inspect
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.nucleo.ia.backends import BackendIA, RespostaIA
from app.nucleo.ia.modelos import ModeloResolvido
from app.nucleo.ia.tarefa import Preparacao, TarefaIA, Verificacao

SEPARADOR_TENTATIVAS = "\n\n----- nova tentativa -----\n\n"


def estimar_tokens(texto: str, caracteres_por_token: float = 1.5) -> int:
    return int(len(texto) / caracteres_por_token + 0.999)


# ---------- parse e validação ----------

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


def validar_json[M: BaseModel](texto: str, schema: type[M]) -> M:
    """Levanta `ValueError` (JSON inválido) ou `ValidationError` (formato errado)."""
    dados = json.loads(extrair_json(texto))
    if not isinstance(dados, dict):
        raise ValueError("a resposta não é um objeto JSON")
    return schema.model_validate(dados)


def descrever_erro(e: Exception) -> str:
    if isinstance(e, ValidationError):
        partes = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()[:8]]
        return "; ".join(partes)
    return str(e)[:500]


def mensagem_de_correcao(user: str, resposta_anterior: str, erro: str, instrucao_final: str) -> str:
    """Nova tentativa: mesma entrada + resposta anterior + erro. A instrução fica na última linha."""
    corpo = user[: -len(instrucao_final)].rstrip() if instrucao_final and user.endswith(instrucao_final) else user
    return (
        f"{corpo}\n\n<resposta_anterior>\n{resposta_anterior[:4000]}\n</resposta_anterior>\n"
        f"<erro_de_validacao>\n{erro}\n</erro_de_validacao>\n\n"
        "Sua resposta anterior não seguiu o formato. Corrija e responda APENAS com o objeto JSON "
        "válido no formato pedido, sem texto antes ou depois."
    )


# ---------- chamada ----------

def _aceita_max_tokens(backend: BackendIA) -> bool:
    """Backends antigos/de teste com `gerar(system, user, modelo)` não recebem `max_tokens` (D-048)."""
    try:
        params = inspect.signature(backend.gerar).parameters
    except (TypeError, ValueError):
        return False
    return "max_tokens" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())


async def _gerar(backend: BackendIA, system: str, user: str, modelo: str, max_tokens: int | None) -> RespostaIA:
    if max_tokens is not None and _aceita_max_tokens(backend):
        return await backend.gerar(system, user, modelo, max_tokens=max_tokens)
    return await backend.gerar(system, user, modelo)


class ResultadoTarefa(BaseModel):
    tarefa: str
    status: Literal["ok", "erro_formato"]
    resposta: Any = None  # instância do `schema` da tarefa (com as marcações da verificação)
    respostas: list[RespostaIA]
    tentativas: int
    erros_validacao: list[str] = []
    resposta_bruta: str | None = None  # só quando terminou em erro de formato
    falhas_verificacao: dict[str, int] = {}
    parcial: bool
    pct_analisado: float
    detalhes_preparacao: dict[str, Any] = {}
    tokens_estimados_entrada: int
    modelo: str
    backend: str
    versao_prompt: str | None

    @property
    def total_falhas_verificacao(self) -> int:
        return sum(self.falhas_verificacao.values())

    @property
    def custo_usd(self) -> float:
        return sum(r.custo_usd for r in self.respostas)

    @property
    def custo_recalculado_usd(self) -> float:
        return sum(r.custo_recalculado_usd for r in self.respostas)

    @property
    def custo_api_sem_cache_usd(self) -> float:
        return sum(r.custo_api_sem_cache_usd for r in self.respostas)

    @property
    def tokens_entrada(self) -> int:
        return sum(r.tokens_entrada for r in self.respostas)

    @property
    def tokens_saida(self) -> int:
        return sum(r.tokens_saida for r in self.respostas)

    @property
    def tokens_cache(self) -> int:
        return sum(r.tokens_cache for r in self.respostas)


async def executar_tarefa[E, R: BaseModel](
    backend: BackendIA,
    tarefa: TarefaIA[E, R],
    entrada: E,
    modelo: ModeloResolvido,
    system: str,
    *,
    caracteres_por_token: float = 1.5,
) -> ResultadoTarefa:
    """Executa uma tarefa de IA com no máximo 1 nova tentativa por erro de formato."""
    user, prep = tarefa.montar_mensagem(entrada)
    respostas: list[RespostaIA] = []
    erros: list[str] = []
    mensagem = user
    comum: dict[str, Any] = {
        "tarefa": tarefa.nome, "parcial": prep.parcial, "pct_analisado": prep.pct_analisado,
        "detalhes_preparacao": dict(prep.detalhes),
        "tokens_estimados_entrada": estimar_tokens(user, caracteres_por_token),
        "versao_prompt": modelo.versao_prompt,
    }
    for tentativa in (1, 2):
        r = await _gerar(backend, system, mensagem, modelo.modelo, modelo.max_tokens_saida)
        respostas.append(r)
        try:
            resposta = validar_json(r.texto, tarefa.schema)
        except (ValueError, ValidationError) as e:
            erros.append(descrever_erro(e))
            mensagem = mensagem_de_correcao(user, r.texto, erros[-1], tarefa.instrucao_final)
            continue
        ver: Verificacao = tarefa.verificar(resposta, entrada, prep)
        return ResultadoTarefa(
            status="ok", resposta=resposta, respostas=respostas, tentativas=tentativa, erros_validacao=erros,
            falhas_verificacao=dict(ver.falhas), modelo=respostas[-1].modelo, backend=respostas[-1].backend,
            **comum,
        )
    return ResultadoTarefa(
        status="erro_formato", respostas=respostas, tentativas=2, erros_validacao=erros,
        resposta_bruta=SEPARADOR_TENTATIVAS.join(r.texto for r in respostas),
        modelo=respostas[-1].modelo, backend=respostas[-1].backend, **comum,
    )


__all__ = ["Preparacao", "ResultadoTarefa", "Verificacao", "descrever_erro", "estimar_tokens", "executar_tarefa",
           "extrair_json", "mensagem_de_correcao", "validar_json"]
