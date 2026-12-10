"""Fachada de compatibilidade (D-044, D-048): o subagente jurídico virou a tarefa
`app/ia/tarefas/relatorio_pagina.py`, executada pelo motor genérico `app/ia/motor.py`.
A conferência de trechos está em `app/ia/verificacao.py`. Código novo deve importar de lá.
"""
from __future__ import annotations

from app.ia.backends import ErroIA
from app.ia.motor import descrever_erro as _descrever_erro
from app.ia.motor import estimar_tokens, extrair_json
from app.ia.motor import mensagem_de_correcao as _mensagem_de_correcao
from app.ia.tarefas.relatorio_pagina import (
    INSTRUCAO_FINAL,
    ConteudoPreparado,
    ResultadoSubagente,
    analisar_conteudo,
    carregar_prompt,
    montar_mensagem,
    preparar_conteudo,
    validar_resposta,
    verificar_trechos,
)
from app.ia.verificacao import normalizar_simples, normalizar_texto, trecho_existe


def mensagem_de_correcao(user: str, resposta_anterior: str, erro: str) -> str:
    return _mensagem_de_correcao(user, resposta_anterior, erro, INSTRUCAO_FINAL)


__all__ = [
    "INSTRUCAO_FINAL", "ConteudoPreparado", "ErroIA", "ResultadoSubagente", "_descrever_erro", "analisar_conteudo",
    "carregar_prompt", "estimar_tokens", "extrair_json", "mensagem_de_correcao", "montar_mensagem",
    "normalizar_simples", "normalizar_texto", "preparar_conteudo", "trecho_existe", "validar_resposta",
    "verificar_trechos",
]
