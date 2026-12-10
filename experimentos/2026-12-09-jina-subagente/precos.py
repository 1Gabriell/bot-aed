"""Tabela de preços usada nos experimentos (USD por milhão de tokens).

Anthropic: https://docs.claude.com/en/docs/about-claude/pricing (consultado em 2026-12-09).
"""

ANTHROPIC = {
    # modelo: lista de faixas (limite de tokens do prompt ou None, preços)
    "claude-opus-5-5": [(None, dict(input=4.00, output=20.00, w5=5.00, w1=8.00, read=0.20))],
    "claude-sonnet-5-5": [(None, dict(input=2.00, output=10.00, w5=2.50, w1=4.00, read=0.10))],
    "claude-haiku-5-5": [
        (100_000, dict(input=0.10, output=0.50, w5=0.125, w1=0.20, read=0.01)),
        (None, dict(input=0.50, output=2.50, w5=0.625, w1=1.00, read=0.05)),
    ],
}


def _faixa(modelo, prompt_tokens):
    for limite, p in ANTHROPIC[modelo]:
        if limite is None or prompt_tokens <= limite:
            return p
    raise ValueError(modelo)


def custo_anthropic(modelo, usage):
    """Custo de uma resposta a partir do objeto usage da API."""
    cc = usage.get("cache_creation") or {}
    w5 = cc.get("ephemeral_5m_input_tokens", 0)
    w1 = cc.get("ephemeral_1h_input_tokens", 0)
    prompt = usage["input_tokens"] + usage["cache_creation_input_tokens"] + usage["cache_read_input_tokens"]
    p = _faixa(modelo, prompt)
    c = (usage["input_tokens"] * p["input"] + usage["output_tokens"] * p["output"]
         + w5 * p["w5"] + w1 * p["w1"] + usage["cache_read_input_tokens"] * p["read"]) / 1e6
    if usage.get("inference_geo") == "us":
        c *= 1.1
    return c


def custo_anthropic_sem_cache(modelo, input_total, output_tokens):
    """Custo se toda a entrada fosse cobrada como entrada normal (sem prompt caching)."""
    p = _faixa(modelo, input_total)
    return (input_total * p["input"] + output_tokens * p["output"]) / 1e6
