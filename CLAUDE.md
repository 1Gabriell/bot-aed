# CLAUDE.md — bot_direito

Sistema que recebe um link, extrai a página com o **Jina Reader** e gera com IA um **relatório
para advogado** com as informações úteis para casos. Python 3.14 + FastAPI.

## Antes de qualquer coisa

1. Leia **`SISTEMA.md`**: é a especificação completa, com as fases de construção, os testes e os
   critérios de pronto. Trabalhe fase por fase, na ordem.
2. Leia **`DECISOES.md`**: decisões já tomadas e o log de consumo do Jina. Não reabra uma decisão
   sem registrar o motivo.
3. `MEDICAO_DE_CUSTOS.md` é a referência de como medir tokens e custos. `experimentos/` guarda
   medições reais: **não altere** nada lá dentro (só crie pastas novas).

## Regras que não podem ser quebradas

- **Cota do Jina: 10 milhões de tokens no total, sem renovação.** Testes automatizados nunca
  chamam o Jina de verdade. Use o cache e as fixtures de `experimentos/2026-12-10-sites-teste/raw/`.
  Nunca extraia de novo os 13 sites de teste. Chamadas reais só na Fase 5, até 100 mil tokens no
  total. Para precisar de mais, **pare e pergunte ao usuário**.
- **Limite por página: 170.000 tokens Jina** (`X-Max-Tokens`), decisão do usuário.
- Toda chamada ao Jina passa por `app/extracao/jina.py`, e toda chamada à IA por
  `app/ia/backends.py`. As duas registram tokens e custo em `data/usage.db`. Nenhum outro módulo
  chama essas APIs diretamente.
- **Segredos:** chaves só no `.env` (que está no `.gitignore`). Nunca imprima, logue, comite ou
  copie o valor de `JINA_API_KEY` ou `ANTHROPIC_API_KEY`. Para checar se existe:
  `grep -c '^JINA_API_KEY=jina_' .env`.
- **Registre cada decisão em `DECISOES.md` na hora em que for tomada**, antes de seguir:
  biblioteca escolhida, mudança de prompt, tratamento de um caso difícil, desvio do `SISTEMA.md`,
  limite ajustado etc. Cada chamada real ao Jina vai também para o log de consumo desse arquivo.
- Não avance de fase com teste falhando. Commit ao fim de cada fase: `fase N: <resumo>`.
- Não implemente o que está fora do escopo (WhatsApp, login, map-reduce). Anote em "Próximas
  etapas" do `SISTEMA.md`, se surgir algo.

## Comandos

```bash
/usr/bin/python3 -m venv .venv            # use /usr/bin/python3; o python3 do PATH é o do Hermes
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q
.venv/bin/python scripts/seed.py          # cache dos 13 sites + semente de consumo do Jina (idempotente)
.venv/bin/python -m app orcamento         # quanto resta da cota do Jina
.venv/bin/python -m app analisar <url> [--modelo haiku|sonnet] [--sem-cache]
.venv/bin/python -m app lote <arquivo.txt>
.venv/bin/python -m app custos --por dia
.venv/bin/uvicorn app.api:app --host 127.0.0.1 --port 8000
```

## IA durante o desenvolvimento

- Backend padrão `LLM_BACKEND=claude_cli`: chama `claude -p` pela assinatura (não há
  `ANTHROPIC_API_KEY` ainda). Rode o subprocesso com `cwd` num diretório temporário **fora do
  projeto**, para o subagente não carregar este arquivo. Detalhes no `SISTEMA.md`, seção 7.1.
- Modelo padrão `claude-haiku-5-5`. O subagente é uma chamada direta, sem ferramentas. Não use
  subagentes do Claude Code para isso (medimos 5,8x mais caro).

## Convenções

- Código e nomes em português quando forem do domínio (`relatorio`, `extracao`, `orcamento`);
  termos técnicos podem ficar em inglês.
- Textos para o usuário final em português do Brasil.
- Datas gravadas em UTC (ISO 8601). Exibição para o advogado no horário de Brasília.
- Tipagem em funções públicas; Pydantic para dados que entram e saem.
- Testes em `tests/`, sem rede: `respx` para HTTP e backend de IA falso.
