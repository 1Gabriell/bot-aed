"""Backend de IA falso para os testes (nenhuma chamada real)."""
from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal

from app.nucleo.ia.backends import RespostaIA
from app.nucleo.usage import context
from app.nucleo.usage.pricing import custo_llm, custo_llm_sem_cache, tabela_padrao
from app.nucleo.usage.store import UsageStore


def relatorio_valido(**kw) -> dict:
    base = {
        "titulo": "Example Domain",
        "tipo_fonte": "outro",
        "resumo": "Página de exemplo reservada para documentação.",
        "relevancia_juridica": "nenhuma",
        "responsavel": {"nome": None, "cnpj": None, "endereco": None, "contatos": []},
        "informacoes_uteis": [
            {"categoria": "outro", "descricao": "Domínio reservado para exemplos.",
             "trecho": "This domain is for use in documentation examples without needing permission."}
        ],
        "pontos_de_atencao": [],
        "dados_pessoais_expostos": [],
        "datas_relevantes": [],
        "limitacoes": [],
    }
    base.update(kw)
    return base


class BackendFalso:
    """Devolve as respostas da lista, em ordem. Grava em llm_calls como um backend real."""

    nome = "falso"

    def __init__(self, respostas: list[str | dict] | Callable[[str, str, str], str], store: UsageStore | None = None):
        self._respostas = respostas
        self.store = store
        self.chamadas: list[dict] = []

    async def gerar(self, system: str, user: str, modelo: str) -> RespostaIA:
        modelo = tabela_padrao().resolver_modelo(modelo)
        self.chamadas.append({"system": system, "user": user, "modelo": modelo})
        if callable(self._respostas):
            texto = self._respostas(system, user, modelo)
        else:
            r = self._respostas[len(self.chamadas) - 1]
            texto = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
        usage = {"input_tokens": len(system + user) // 2, "output_tokens": len(texto) // 3,
                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
        custo = custo_llm(modelo, usage)
        if self.store is not None:
            self.store.registrar_llm(origin="bot_api", ctx=context.current(), model=modelo, usage=usage,
                                     pricing_version="teste", cost_usd=custo,
                                     message_id=f"msg_falso_{id(self)}_{len(self.chamadas)}")
        return RespostaIA(
            texto=texto, usage=usage, custo_usd=float(custo), custo_recalculado_usd=float(custo),
            custo_api_sem_cache_usd=float(custo_llm_sem_cache(modelo, usage)), modelo=modelo,
            backend=self.nome, message_id=f"msg_{len(self.chamadas)}",
        )


ZERO = Decimal(0)
