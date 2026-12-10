#!/usr/bin/env python3
"""Recalcula o custo do experimento a partir dos transcripts do Claude Code
e compara com o total_cost_usd informado pelo próprio Claude Code.

Uso:  python3 verificar.py
Saída esperada: custo recalculado == 0.00563035 (diferença 0).
"""
import json
from pathlib import Path

AQUI = Path(__file__).parent

# Claude Haiku 5.5, prompts <= 100k tokens, USD por milhão de tokens
# (docs.claude.com/en/docs/about-claude/pricing, consultado em 2026-12-09)
PRECO = {"input": 0.10, "output": 0.50, "cache_5m": 0.125, "cache_1h": 0.20, "cache_read": 0.01}


def custo(usage: dict) -> float:
    cc = usage.get("cache_creation") or {}
    return (
        usage.get("input_tokens", 0) * PRECO["input"]
        + usage.get("output_tokens", 0) * PRECO["output"]
        + cc.get("ephemeral_5m_input_tokens", 0) * PRECO["cache_5m"]
        + cc.get("ephemeral_1h_input_tokens", 0) * PRECO["cache_1h"]
        + usage.get("cache_read_input_tokens", 0) * PRECO["cache_read"]
    ) / 1_000_000


def ler_transcript(path: Path):
    """Retorna uma linha por mensagem da API (dedupe por message.id)."""
    vistos = set()
    for linha in path.read_text().splitlines():
        r = json.loads(linha)
        if r.get("type") != "assistant":
            continue
        msg = r["message"]
        if msg["id"] in vistos:  # thinking + text da mesma resposta repetem o usage
            continue
        vistos.add(msg["id"])
        yield {
            "agente": f"subagente:{r.get('agentId')}" if r.get("isSidechain") else "principal",
            "message_id": msg["id"],
            "model": msg.get("model"),
            "usage": msg["usage"],
        }


def main():
    linhas = []
    for f in sorted((AQUI / "transcripts").glob("*.jsonl")):
        linhas.extend(ler_transcript(f))

    por_agente: dict[str, float] = {}
    for l in linhas:
        c = custo(l["usage"])
        por_agente[l["agente"]] = por_agente.get(l["agente"], 0) + c
        u = l["usage"]
        print(f'{l["agente"]:<28} {l["message_id"][-8:]}  in={u["input_tokens"]:>3} '
              f'out={u["output_tokens"]:>4} cache_w={u["cache_creation_input_tokens"]:>6} '
              f'cache_r={u["cache_read_input_tokens"]:>6}  ${c:.6f}')

    total = sum(por_agente.values())
    print()
    for agente, c in por_agente.items():
        print(f"{agente:<28} ${c:.8f}  ({c / total:.0%})")

    # total_cost_usd do último evento "result" (é cumulativo na sessão)
    resultados = [json.loads(l) for l in (AQUI / "stream.jsonl").read_text().splitlines()]
    oficial = [r for r in resultados if r.get("type") == "result"][-1]["total_cost_usd"]
    print(f"\nrecalculado: ${total:.8f}")
    print(f"oficial:     ${oficial:.8f}")
    print(f"diferença:   ${abs(total - oficial):.10f}")
    assert abs(total - oficial) < 1e-9, "custo recalculado não bate com o oficial"
    print("OK: recálculo bate com o total_cost_usd do Claude Code")


if __name__ == "__main__":
    main()
