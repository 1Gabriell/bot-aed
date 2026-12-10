"""Identidade de quem faz cada chamada (MEDICAO_DE_CUSTOS.md, seção 5.2).

O contexto é propagado com `contextvars`, então funciona com `asyncio.gather` sem passar ids
manualmente: cada tarefa herda uma cópia do contexto de quem a criou.
"""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class AgentCtx:
    trace_id: str
    agent_run_id: str
    parent_agent_run_id: str | None
    agent_name: str
    depth: int
    user_id: str | None = None
    feature: str | None = None


_ctx: ContextVar[AgentCtx | None] = ContextVar("agent_ctx", default=None)


def current() -> AgentCtx | None:
    return _ctx.get()


@asynccontextmanager
async def trace(
    user_id: str | None = None, feature: str | None = None, agent_name: str = "orquestrador"
) -> AsyncIterator[AgentCtx]:
    ctx = AgentCtx(uuid.uuid4().hex, uuid.uuid4().hex, None, agent_name, 0, user_id, feature)
    token = _ctx.set(ctx)
    try:
        yield ctx
    finally:
        _ctx.reset(token)


@asynccontextmanager
async def subagent(agent_name: str) -> AsyncIterator[AgentCtx]:
    parent = _ctx.get()
    if parent is None:
        raise RuntimeError("subagent() fora de um trace()")
    ctx = replace(
        parent,
        agent_run_id=uuid.uuid4().hex,
        parent_agent_run_id=parent.agent_run_id,
        agent_name=agent_name,
        depth=parent.depth + 1,
    )
    token = _ctx.set(ctx)
    try:
        yield ctx
    finally:
        _ctx.reset(token)
