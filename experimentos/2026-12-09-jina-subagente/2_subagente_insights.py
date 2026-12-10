#!/usr/bin/env python3
"""Etapa 2: subagente de insights sobre o conteúdo extraído pelo Jina.

Mede com `claude -p` (assinatura), em configuração próxima de uma chamada direta
à API: prompt de sistema próprio e nenhuma ferramenta (--tools ""), então o
overhead do Claude Code fica mínimo. Uma rodada "baseline" com documento vazio
mede o custo fixo (prompt de sistema + instrução), que é subtraído para chegar
aos tokens do documento no tokenizer do Claude.
"""
import json, subprocess, sys
from pathlib import Path

AQUI = Path(__file__).parent
sys.path.insert(0, str(AQUI))
from precos import custo_anthropic  # noqa: E402

MODELOS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}

SYSTEM = """Você é um subagente analista de um bot jurídico brasileiro.
Recebe o conteúdo de uma página web já convertido para markdown e devolve os
insights principais para o agente orquestrador. Responda em português, em no
máximo 300 palavras, neste formato:

RESUMO: 2-3 frases sobre do que trata a página.
PONTOS PRINCIPAIS: até 6 tópicos curtos, citando artigos/seções quando houver.
RELEVÂNCIA PARA O CIDADÃO: 1-2 frases práticas.
CONFIABILIDADE: fonte oficial, enciclopédica, notícia ou opinião; e se o texto parece atualizado."""

PEDIDO = "Extraia os insights principais do documento acima."


def rodar(modelo_alias, documento):
    entrada = f"<documento>\n{documento}\n</documento>\n"
    p = subprocess.run(
        ["claude", "-p", PEDIDO, "--system-prompt", SYSTEM, "--tools", "",
         "--model", modelo_alias, "--output-format", "json", "--no-session-persistence"],
        input=entrada, capture_output=True, text=True, timeout=600, cwd=AQUI,
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr or p.stdout)
    return json.loads(p.stdout)


def main():
    jina = {r["pagina"]: r for r in json.loads((AQUI / "jina_resultados.json").read_text())}
    (AQUI / "runs").mkdir(exist_ok=True)
    resultados = []
    casos = [("baseline_vazio", "")] + [(n, (AQUI / "paginas" / f"{n}.md").read_text()) for n in jina]
    for alias, modelo in MODELOS.items():
        for nome, doc in casos:
            out = rodar(alias, doc)
            (AQUI / "runs" / f"{alias}__{nome}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
            u = out["usage"]
            cc = u.get("cache_creation") or {}
            entrada_total = u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]
            recalculado = custo_anthropic(modelo, u)
            r = {
                "modelo": modelo, "pagina": nome,
                "jina_tokens": jina.get(nome, {}).get("jina_tokens", 0),
                "caracteres": len(doc),
                "claude_input_total": entrada_total,
                "input_tokens": u["input_tokens"],
                "cache_write_5m": cc.get("ephemeral_5m_input_tokens", 0),
                "cache_write_1h": cc.get("ephemeral_1h_input_tokens", 0),
                "cache_read": u["cache_read_input_tokens"],
                "output_tokens": u["output_tokens"],
                "num_turns": out.get("num_turns"),
                "custo_claude_code_usd": out["total_cost_usd"],
                "custo_recalculado_usd": recalculado,
                "resposta": out.get("result"),
            }
            resultados.append(r)
            print(f'{modelo:<18} {nome:<30} in={entrada_total:>6} out={r["output_tokens"]:>4} '
                  f'${r["custo_claude_code_usd"]:.5f} (recalc ${recalculado:.5f})', flush=True)
    (AQUI / "subagente_resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
