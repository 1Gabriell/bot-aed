#!/usr/bin/env python3
"""Etapa 3: consolida Jina + subagente e projeta custo por 1.000 páginas."""
import json
from pathlib import Path
from precos import custo_anthropic_sem_cache

AQUI = Path(__file__).parent
JINA_USD_POR_MILHAO = 0.05  # pacote de US$ 50 / 1 bilhão de tokens (conferir no painel do Jina)

jina = {r["pagina"]: r for r in json.loads((AQUI / "jina_resultados.json").read_text())}
sub = json.loads((AQUI / "subagente_resultados.json").read_text())
base = {r["modelo"]: r["claude_input_total"] for r in sub if r["pagina"] == "baseline_vazio"}

print("## Tokens: Jina x Claude para o mesmo conteúdo\n")
print("| Página | Caracteres | Tokens Jina | Tokens Claude (doc) | Claude/Jina | Chars/token Claude |")
print("|---|---|---|---|---|---|")
for r in sub:
    if r["modelo"] != "claude-haiku-5-5" or r["pagina"] == "baseline_vazio":
        continue
    doc = r["claude_input_total"] - base[r["modelo"]]
    print(f'| {r["pagina"]} | {r["caracteres"]:,} | {r["jina_tokens"]:,} | {doc:,} | '
          f'{doc / r["jina_tokens"]:.2f}x | {r["caracteres"] / doc:.2f} |')

print("\n## Custo por página (Jina + subagente)\n")
print("| Modelo | Página | Jina US$ | Subagente via API sem cache US$ | Medido no Claude Code US$ | Total pipeline (API) US$ | Por 1.000 páginas US$ | Palavras na resposta |")
print("|---|---|---|---|---|---|---|---|")
for r in sub:
    if r["pagina"] == "baseline_vazio":
        continue
    j = jina[r["pagina"]]["jina_tokens"] * JINA_USD_POR_MILHAO / 1e6
    api = custo_anthropic_sem_cache(r["modelo"], r["claude_input_total"], r["output_tokens"])
    palavras = len((r["resposta"] or "").split())
    print(f'| {r["modelo"]} | {r["pagina"]} | {j:.6f} | {api:.5f} | {r["custo_claude_code_usd"]:.5f} | '
          f'{j + api:.5f} | {1000 * (j + api):.2f} | {palavras} |')

cc = json.loads((AQUI / "claude_code_subagente_resultado.json").read_text())
print("\n## Mesmo trabalho com subagente real do Claude Code (Sonnet 5.5, lei_14181)\n")
print("| Agente | Chamadas | Entrada total | Saída | Custo US$ |")
print("|---|---|---|---|---|")
for k, a in cc.items():
    print(f'| {k} | {a["chamadas"]} | {a["input_total"]:,} | {a["out"]:,} | {a["custo"]:.5f} |')
print(f'| total | | | | {sum(a["custo"] for a in cc.values()):.5f} |')
