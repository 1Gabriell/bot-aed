"""Gravação de tokens e custos em SQLite (`data/usage.db`), schema da MEDICAO_DE_CUSTOS.md, seção 7.

Além de `llm_calls` e `external_calls`, há a tabela `analises` (uma linha por análise de URL),
que liga o `trace_id` à URL e permite agrupar custos por URL mesmo quando a página veio do
cache e não houve chamada ao Jina (DECISOES.md D-020).
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from app.nucleo.usage.context import AgentCtx
from app.nucleo.usage.pricing import TokensUso

SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_calls (
    id                    INTEGER PRIMARY KEY,
    ts                    TEXT    NOT NULL,
    origin                TEXT    NOT NULL CHECK (origin IN ('bot_api','bot_sdk','dev_claude_code')),
    environment           TEXT    NOT NULL DEFAULT 'dev',
    trace_id              TEXT,
    agent_run_id          TEXT,
    parent_agent_run_id   TEXT,
    agent_name            TEXT,
    depth                 INTEGER NOT NULL DEFAULT 0,
    user_id               TEXT,
    conversation_id       TEXT,
    feature               TEXT,
    session_id            TEXT,
    claude_code_version   TEXT,
    model                 TEXT    NOT NULL,
    message_id            TEXT,
    status                TEXT    NOT NULL DEFAULT 'ok',
    error                 TEXT,
    latency_ms            INTEGER,
    input_tokens          INTEGER NOT NULL DEFAULT 0,
    output_tokens         INTEGER NOT NULL DEFAULT 0,
    cache_write_5m_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_1h_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens     INTEGER NOT NULL DEFAULT 0,
    web_search_requests   INTEGER NOT NULL DEFAULT 0,
    inference_geo         TEXT,
    service_tier          TEXT,
    usage_json            TEXT    NOT NULL,
    pricing_version       TEXT    NOT NULL,
    cost_usd              REAL    NOT NULL,
    cost_bot_estimated_usd REAL,
    UNIQUE (origin, message_id)
);
CREATE INDEX IF NOT EXISTS ix_calls_trace ON llm_calls(trace_id);
CREATE INDEX IF NOT EXISTS ix_calls_ts    ON llm_calls(ts);
CREATE INDEX IF NOT EXISTS ix_calls_user  ON llm_calls(user_id, ts);

CREATE TABLE IF NOT EXISTS external_calls (
    id                  INTEGER PRIMARY KEY,
    ts                  TEXT    NOT NULL,
    environment         TEXT    NOT NULL DEFAULT 'dev',
    provider            TEXT    NOT NULL,
    trace_id            TEXT,
    agent_run_id        TEXT,
    agent_name          TEXT,
    user_id             TEXT,
    target              TEXT,
    status              TEXT    NOT NULL DEFAULT 'ok',
    http_status         INTEGER,
    latency_ms          INTEGER,
    units               INTEGER NOT NULL,
    content_chars       INTEGER,
    usage_json          TEXT,
    pricing_version     TEXT    NOT NULL,
    cost_usd            REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ext_trace ON external_calls(trace_id);

CREATE TABLE IF NOT EXISTS analises (
    trace_id    TEXT PRIMARY KEY,
    ts          TEXT NOT NULL,
    environment TEXT NOT NULL DEFAULT 'dev',
    url         TEXT NOT NULL,
    status      TEXT,
    modelo      TEXT,
    pasta       TEXT
);
"""

STATUS_JINA_COBRADO = ("ok", "erro_cobrado")


def agora_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class TotaisTrace:
    llm_usd: float
    externo_usd: float
    jina_tokens: int
    llm_chamadas: int

    @property
    def total_usd(self) -> float:
        return self.llm_usd + self.externo_usd


# Fluxo a partir da `feature` do trace (D-053): `analise_url` é o fluxo `pagina_web`; linhas antigas
# do Jina sem `feature` também.
FLUXO_LLM = ("CASE WHEN l.feature IS NULL OR l.feature = 'analise_url' THEN 'pagina_web' "
             "ELSE l.feature END")
FLUXO_EXT = ("CASE WHEN e.feature = 'analise_url' OR (e.feature IS NULL AND e.provider = 'jina_reader') "
             "THEN 'pagina_web' ELSE COALESCE(e.feature, '(sem fluxo)') END")


class UsageStore:
    def __init__(self, path: Path, environment: str = "dev") -> None:
        self.path = Path(path)
        self.environment = environment
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            self._migrar(c)

    @staticmethod
    def _migrar(c: sqlite3.Connection) -> None:
        """Colunas acrescentadas depois da criação do banco (D-053)."""
        colunas = {r["name"] for r in c.execute("PRAGMA table_info(external_calls)")}
        if "feature" not in colunas:
            c.execute("ALTER TABLE external_calls ADD COLUMN feature TEXT")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ---------- gravação ----------

    def registrar_llm(
        self,
        *,
        origin: Literal["bot_api", "bot_sdk", "dev_claude_code"],
        ctx: AgentCtx | None,
        model: str,
        usage: dict[str, Any],
        pricing_version: str,
        cost_usd: Decimal | float,
        cost_bot_estimated_usd: Decimal | float | None = None,
        message_id: str | None = None,
        session_id: str | None = None,
        claude_code_version: str | None = None,
        status: str = "ok",
        error: str | None = None,
        latency_ms: int | None = None,
    ) -> int | None:
        """Grava uma chamada à IA. Idempotente por (origin, message_id): devolve None se repetida."""
        t = TokensUso.de_usage(usage)
        with self._conn() as c:
            cur = c.execute(
                """INSERT OR IGNORE INTO llm_calls (
                    ts, origin, environment, trace_id, agent_run_id, parent_agent_run_id, agent_name,
                    depth, user_id, feature, session_id, claude_code_version, model, message_id,
                    status, error, latency_ms, input_tokens, output_tokens, cache_write_5m_tokens,
                    cache_write_1h_tokens, cache_read_tokens, web_search_requests, inference_geo,
                    service_tier, usage_json, pricing_version, cost_usd, cost_bot_estimated_usd)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    agora_utc(), origin, self.environment,
                    ctx.trace_id if ctx else None,
                    ctx.agent_run_id if ctx else None,
                    ctx.parent_agent_run_id if ctx else None,
                    ctx.agent_name if ctx else None,
                    ctx.depth if ctx else 0,
                    ctx.user_id if ctx else None,
                    ctx.feature if ctx else None,
                    session_id, claude_code_version, model, message_id, status, error, latency_ms,
                    t.input, t.output, t.cache_write_5m, t.cache_write_1h, t.cache_read,
                    t.web_search_requests, t.inference_geo, t.service_tier,
                    json.dumps(usage, ensure_ascii=False, default=str), pricing_version,
                    float(cost_usd),
                    float(cost_bot_estimated_usd) if cost_bot_estimated_usd is not None else None,
                ),
            )
            return cur.lastrowid if cur.rowcount else None

    def registrar_externo(
        self,
        *,
        provider: str,
        ctx: AgentCtx | None,
        target: str,
        units: int,
        pricing_version: str,
        cost_usd: Decimal | float,
        status: str = "ok",
        http_status: int | None = None,
        latency_ms: int | None = None,
        content_chars: int | None = None,
        usage: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> int:
        with self._conn() as c:
            cur = c.execute(
                """INSERT INTO external_calls (
                    ts, environment, provider, trace_id, agent_run_id, agent_name, user_id, feature, target,
                    status, http_status, latency_ms, units, content_chars, usage_json,
                    pricing_version, cost_usd)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ts or agora_utc(), self.environment, provider,
                    ctx.trace_id if ctx else None,
                    ctx.agent_run_id if ctx else None,
                    ctx.agent_name if ctx else None,
                    ctx.user_id if ctx else None,
                    ctx.feature if ctx else None,
                    target, status, http_status, latency_ms, units, content_chars,
                    json.dumps(usage, ensure_ascii=False) if usage is not None else None,
                    pricing_version, float(cost_usd),
                ),
            )
            return int(cur.lastrowid)

    def registrar_analise(
        self, *, trace_id: str, url: str, status: str | None = None,
        modelo: str | None = None, pasta: str | None = None,
    ) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO analises (trace_id, ts, environment, url, status, modelo, pasta)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(trace_id) DO UPDATE SET
                     status=excluded.status, modelo=excluded.modelo, pasta=excluded.pasta""",
                (trace_id, agora_utc(), self.environment, url, status, modelo, pasta),
            )

    # ---------- consultas ----------

    def existe_externo(self, provider: str, target: str) -> bool:
        with self._conn() as c:
            r = c.execute(
                "SELECT 1 FROM external_calls WHERE provider=? AND target=? LIMIT 1", (provider, target)
            ).fetchone()
            return r is not None

    def jina_consumido_total(self) -> int:
        """Tokens Jina já descontados da cota (todas as chamadas cobradas, de qualquer ambiente)."""
        with self._conn() as c:
            r = c.execute(
                f"SELECT COALESCE(SUM(units), 0) FROM external_calls WHERE provider='jina_reader' "
                f"AND status IN ({','.join('?' * len(STATUS_JINA_COBRADO))})",
                STATUS_JINA_COBRADO,
            ).fetchone()
            return int(r[0])

    def totais_trace(self, trace_id: str) -> TotaisTrace:
        with self._conn() as c:
            llm = c.execute(
                "SELECT COALESCE(SUM(cost_usd),0), COUNT(*) FROM llm_calls WHERE trace_id=?", (trace_id,)
            ).fetchone()
            ext = c.execute(
                "SELECT COALESCE(SUM(cost_usd),0), COALESCE(SUM(CASE WHEN provider='jina_reader' "
                "THEN units ELSE 0 END),0) FROM external_calls WHERE trace_id=?",
                (trace_id,),
            ).fetchone()
            return TotaisTrace(float(llm[0]), float(ext[0]), int(ext[1]), int(llm[1]))

    def custo_llm_agente(self, agent_run_id: str) -> dict[str, float]:
        """Soma de `llm_calls` de um subagente (ex.: a análise de um processo), novas tentativas inclusive."""
        with self._conn() as c:
            r = c.execute(
                """SELECT COUNT(*) AS chamadas, COALESCE(SUM(cost_usd),0) AS custo_usd,
                          COALESCE(SUM(COALESCE(cost_bot_estimated_usd, cost_usd)),0) AS custo_api_sem_cache_usd
                   FROM llm_calls WHERE agent_run_id=?""", (agent_run_id,)).fetchone()
        return {"chamadas": int(r["chamadas"]), "custo_usd": float(r["custo_usd"]),
                "custo_api_sem_cache_usd": float(r["custo_api_sem_cache_usd"])}

    def chamadas_llm(self, trace_id: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM llm_calls WHERE trace_id=? ORDER BY id", (trace_id,))]

    def chamadas_externas(self, trace_id: str | None = None) -> list[dict[str, Any]]:
        with self._conn() as c:
            if trace_id is None:
                rows = c.execute("SELECT * FROM external_calls ORDER BY id")
            else:
                rows = c.execute("SELECT * FROM external_calls WHERE trace_id=? ORDER BY id", (trace_id,))
            return [dict(r) for r in rows]

    def custos(
        self, por: Literal["url", "modelo", "dia", "origem", "fluxo"] = "dia", desde: str | None = None
    ) -> list[dict[str, Any]]:
        """Custos agrupados (MEDICAO_DE_CUSTOS.md, seção 8), somando IA e serviços externos.

        As origens nunca são misturadas: a coluna `origem` sempre vem no agrupamento da IA.
        """
        desde = desde or "0000"
        chave_llm = {
            "dia": "substr(l.ts,1,10)",
            "modelo": "l.model",
            "url": "COALESCE(a.url, '(sem url)')",
            "origem": "l.origin",
            "fluxo": FLUXO_LLM,
        }[por]
        chave_ext = {
            "dia": "substr(e.ts,1,10)",
            "modelo": "'(extração: ' || e.provider || ')'",
            "url": "COALESCE(a.url, e.target, '(sem url)')",
            "origem": "e.provider",
            "fluxo": FLUXO_EXT,
        }[por]
        # O DJEN não tem URL (o target é um hash da consulta): fica fora do agrupamento por URL (D-050).
        filtro_ext = "AND e.provider != 'djen'" if por == "url" else ""
        with self._conn() as c:
            llm = c.execute(
                f"""SELECT {chave_llm} AS chave, l.origin AS origem, COUNT(*) AS chamadas,
                           SUM(l.input_tokens + l.cache_write_5m_tokens + l.cache_write_1h_tokens
                               + l.cache_read_tokens) AS tokens_entrada,
                           SUM(l.output_tokens) AS tokens_saida,
                           SUM(l.cost_usd) AS custo_usd,
                           SUM(COALESCE(l.cost_bot_estimated_usd, l.cost_usd)) AS custo_api_estimado_usd
                    FROM llm_calls l LEFT JOIN analises a ON a.trace_id = l.trace_id
                    WHERE l.ts >= ? GROUP BY 1, 2 ORDER BY 1, 2""",
                (desde,),
            ).fetchall()
            ext = c.execute(
                f"""SELECT {chave_ext} AS chave, e.provider AS origem, COUNT(*) AS chamadas,
                           SUM(e.units) AS unidades, SUM(e.cost_usd) AS custo_usd
                    FROM external_calls e LEFT JOIN analises a ON a.trace_id = e.trace_id
                    WHERE e.ts >= ? {filtro_ext} GROUP BY 1, 2 ORDER BY 1, 2""",
                (desde,),
            ).fetchall()
        return [{"tipo": "ia", **dict(r)} for r in llm] + [{"tipo": "externo", **dict(r)} for r in ext]


_stores: dict[Path, UsageStore] = {}


def store_padrao() -> UsageStore:
    """O `UsageStore` de `data/usage.db` (ou de `DIR_DADOS`), um por caminho."""
    from app.nucleo import config

    s = config.get_settings()
    path = s.arquivo_usage_db
    if path not in _stores:
        _stores[path] = UsageStore(path, environment=s.environment)
    return _stores[path]
