"""Único lugar do sistema que chama a IA (SISTEMA.md, seção 7.1).

Contrato único (SISTEMA_DJEN.md, seção 4.2): `gerar(system, user, modelo, max_tokens=None) ->
RespostaIA`, com `usage` sempre no formato normalizado da Messages API. Todo backend grava cada
chamada em `llm_calls` (tokens, custo, contexto do agente atual).

- `ClaudeCliBackend` (`claude_cli`): `claude -p` pela assinatura, sem ferramentas e com `cwd`
  num diretório temporário fora do projeto. `origin='bot_sdk'`; grava o `total_cost_usd`
  informado e o custo estimado via API sem cache.
- `AnthropicApiBackend` (`anthropic_api`): SDK `anthropic`. `origin='bot_api'`.

Para adicionar um provedor (não implementado agora): uma classe com `nome`, `provedor` e `gerar`
que converta o `usage` dele para o formato normalizado; registrá-la em `BACKENDS`; preços em
`config/pricing.yaml`; apelido e `provedores.<nome>.backends` em `config/modelos.yaml`.
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel

from app.nucleo.config import Settings
from app.nucleo.usage import context
from app.nucleo.usage.pricing import TabelaPrecos, custo_llm, custo_llm_sem_cache
from app.nucleo.usage.store import UsageStore


class ErroIA(Exception):
    """A chamada à IA falhou (processo, rede, autenticação ou resposta vazia)."""


class RespostaIA(BaseModel):
    texto: str
    usage: dict[str, Any]
    custo_usd: float  # informado pelo backend (claude_cli) ou calculado pelo usage (API)
    custo_recalculado_usd: float  # pela tabela de preços, a partir do usage
    custo_api_sem_cache_usd: float  # o que a API cobraria por esta página única, sem cache
    modelo: str
    backend: str
    message_id: str | None = None
    session_id: str | None = None
    latency_ms: int | None = None
    stop_reason: str | None = None

    @property
    def tokens_entrada(self) -> int:
        u = self.usage
        return int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0) + int(
            u.get("cache_read_input_tokens") or 0
        )

    @property
    def tokens_saida(self) -> int:
        return int(self.usage.get("output_tokens") or 0)

    @property
    def tokens_cache(self) -> int:
        return int(self.usage.get("cache_creation_input_tokens") or 0) + int(self.usage.get("cache_read_input_tokens") or 0)


class BackendIA(Protocol):
    nome: str  # 'claude_cli' | 'anthropic_api' | futuro: 'openai_api' ...
    provedor: str  # 'anthropic' | ...

    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA: ...


def _limpo(v: Any) -> Any:
    """Converte objetos do SDK em tipos JSON simples."""
    return json.loads(json.dumps(v, default=lambda o: getattr(o, "model_dump", lambda: str(o))()))


class ClaudeCliBackend:
    nome = "claude_cli"
    provedor = "anthropic"

    def __init__(self, settings: Settings, store: UsageStore, tabela: TabelaPrecos) -> None:
        self.settings = settings
        self.store = store
        self.tabela = tabela
        self._versao: str | None = None

    async def _versao_claude(self) -> str | None:
        if self._versao is None:
            try:
                p = await asyncio.create_subprocess_exec(
                    self.settings.claude_cli_bin, "--version",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                out, _ = await asyncio.wait_for(p.communicate(), 30)
                self._versao = out.decode().strip().split(" ")[0] or None
            except (OSError, asyncio.TimeoutError):
                self._versao = None
        return self._versao

    @staticmethod
    def separar_instrucao(user: str) -> tuple[str, str]:
        """O conteúdo vai pelo stdin e a última linha (a instrução) como argumento de `-p`."""
        corpo, _, ultima = user.rstrip().rpartition("\n")
        if not corpo:
            return user, "Responda conforme as instruções."
        return corpo + "\n", ultima.strip()

    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA:
        # `max_tokens` é ignorado: o `claude -p` não tem essa opção; o limite fica no prompt (D-048).
        modelo = self.tabela.resolver_modelo(modelo)
        stdin, instrucao = self.separar_instrucao(user)
        cmd = [
            self.settings.claude_cli_bin, "-p", instrucao,
            "--system-prompt", system,
            "--tools", "",
            "--model", modelo,
            "--output-format", "json",
            "--no-session-persistence",
        ]
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # usar a assinatura
        versao = await self._versao_claude()
        t0 = time.monotonic()
        # cwd fora do projeto: o subagente não pode carregar o CLAUDE.md deste repositório
        with tempfile.TemporaryDirectory(prefix="bot_aed_ia_") as tmp:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, cwd=tmp, env=env,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except OSError as e:
                raise ErroIA(f"não foi possível executar o claude CLI: {e}") from None
            try:
                out, err = await asyncio.wait_for(
                    proc.communicate(stdin.encode("utf-8")), self.settings.claude_cli_timeout_s
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                self._registrar_erro(modelo, "timeout", int((time.monotonic() - t0) * 1000), versao)
                raise ErroIA(f"claude CLI passou de {self.settings.claude_cli_timeout_s} s") from None
        ms = int((time.monotonic() - t0) * 1000)
        try:
            dados = json.loads(out.decode("utf-8"))
        except ValueError:
            msg = (err.decode("utf-8", "replace") or out.decode("utf-8", "replace"))[-500:]
            self._registrar_erro(modelo, f"saída não-JSON (código {proc.returncode}): {msg}", ms, versao)
            raise ErroIA(f"claude CLI falhou (código {proc.returncode}): {msg}") from None

        usage = dados.get("usage") or {}
        modelos = list((dados.get("modelUsage") or {}).keys())
        modelo_resp = modelos[0] if len(modelos) == 1 else modelo
        recalculado = custo_llm(modelo_resp, usage, self.tabela) if usage else Decimal(0)
        sem_cache = custo_llm_sem_cache(modelo_resp, usage, self.tabela) if usage else Decimal(0)
        informado = dados.get("total_cost_usd")
        custo = Decimal(str(informado)) if informado is not None else recalculado
        erro = bool(dados.get("is_error")) or proc.returncode != 0
        texto = dados.get("result") or ""
        self.store.registrar_llm(
            origin="bot_sdk", ctx=context.current(), model=modelo_resp, usage=usage,
            pricing_version=self.tabela.version, cost_usd=custo, cost_bot_estimated_usd=sem_cache,
            message_id=None, session_id=dados.get("session_id"), claude_code_version=versao,
            status="error" if erro else "ok",
            error=(str(dados.get("subtype") or "") + " " + texto[:300]).strip() if erro else None,
            latency_ms=ms,
        )
        if erro:
            raise ErroIA(f"claude CLI devolveu erro ({dados.get('subtype')}): {texto[:300]}")
        if not texto.strip():
            raise ErroIA("claude CLI devolveu resposta vazia")
        return RespostaIA(
            texto=texto, usage=usage, custo_usd=float(custo), custo_recalculado_usd=float(recalculado),
            custo_api_sem_cache_usd=float(sem_cache), modelo=modelo_resp, backend=self.nome,
            session_id=dados.get("session_id"), latency_ms=ms, stop_reason=dados.get("stop_reason"),
        )

    def _registrar_erro(self, modelo: str, erro: str, ms: int, versao: str | None) -> None:
        self.store.registrar_llm(
            origin="bot_sdk", ctx=context.current(), model=modelo, usage={},
            pricing_version=self.tabela.version, cost_usd=0, status="error", error=erro[:500],
            latency_ms=ms, claude_code_version=versao,
        )


class AnthropicApiBackend:
    nome = "anthropic_api"
    provedor = "anthropic"

    def __init__(self, settings: Settings, store: UsageStore, tabela: TabelaPrecos, client: Any = None) -> None:
        self.settings = settings
        self.store = store
        self.tabela = tabela
        self._client = client

    def _cliente(self) -> Any:
        if self._client is None:
            if self.settings.anthropic_api_key is None or not self.settings.anthropic_api_key.get_secret_value():
                raise ErroIA("ANTHROPIC_API_KEY não configurada no .env (backend anthropic_api)")
            import anthropic

            self._client = anthropic.AsyncAnthropic(api_key=self.settings.anthropic_api_key.get_secret_value())
        return self._client

    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA:
        modelo = self.tabela.resolver_modelo(modelo)
        cli = self._cliente()
        t0 = time.monotonic()
        try:
            resp = await cli.messages.create(
                model=modelo, system=system, max_tokens=max_tokens or self.settings.llm_max_tokens_saida,
                messages=[{"role": "user", "content": user}],
            )
        except Exception as e:  # noqa: BLE001 - gravar qualquer falha e repassar como ErroIA
            self.store.registrar_llm(
                origin="bot_api", ctx=context.current(), model=modelo, usage={},
                pricing_version=self.tabela.version, cost_usd=0, status="error",
                error=f"{type(e).__name__}: {str(e)[:300]}", latency_ms=int((time.monotonic() - t0) * 1000),
            )
            raise ErroIA(f"falha na API da Anthropic: {type(e).__name__}") from e
        ms = int((time.monotonic() - t0) * 1000)
        usage = _limpo(resp.usage)
        modelo_resp = getattr(resp, "model", None) or modelo
        custo = custo_llm(modelo_resp, usage, self.tabela)
        sem_cache = custo_llm_sem_cache(modelo_resp, usage, self.tabela)
        self.store.registrar_llm(
            origin="bot_api", ctx=context.current(), model=modelo_resp, usage=usage,
            pricing_version=self.tabela.version, cost_usd=custo, message_id=resp.id, latency_ms=ms,
        )
        texto = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text")
        return RespostaIA(
            texto=texto, usage=usage, custo_usd=float(custo), custo_recalculado_usd=float(custo),
            custo_api_sem_cache_usd=float(sem_cache), modelo=modelo_resp, backend=self.nome,
            message_id=resp.id, latency_ms=ms, stop_reason=getattr(resp, "stop_reason", None),
        )


BACKENDS: dict[str, type] = {
    ClaudeCliBackend.nome: ClaudeCliBackend,
    AnthropicApiBackend.nome: AnthropicApiBackend,
}


def criar_backend(nome: str, settings: Settings, store: UsageStore, tabela: TabelaPrecos) -> BackendIA:
    if nome not in BACKENDS:
        raise ValueError(f"backend de IA desconhecido: {nome}")
    return BACKENDS[nome](settings, store, tabela)
