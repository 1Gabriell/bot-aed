# CLAUDE.md — bot-aed

Sistema que recebe um link, extrai a página com o **Jina Reader** e gera com IA um **relatório
para advogado** com as informações úteis para casos. Fases 6 a 9: consulta as comunicações do
**DJEN** (por processo, OAB ou parte) e gera um relatório de situação processual. Python 3.14 + FastAPI.

## Antes de qualquer coisa

1. Leia **`SISTEMA.md`**: é a especificação completa, com as fases de construção, os testes e os
   critérios de pronto. Trabalhe fase por fase, na ordem. As Fases 0 a 5 estão concluídas; as
   **Fases 6 a 9 estão em `SISTEMA_DJEN.md`**.
2. Leia **`DECISOES.md`**: decisões já tomadas e o log de consumo do Jina. Não reabra uma decisão
   sem registrar o motivo.
3. `MEDICAO_DE_CUSTOS.md` é a referência de como medir tokens e custos. `experimentos/` guarda
   medições reais: **não altere** nada lá dentro (só crie pastas novas).

## Estrutura (D-055)

O código está separado em três partes, com dependência num só sentido (garantida por
`tests/test_arquitetura.py`):

- `app/nucleo/`: o que as duas partes usam (configuração, `usage/` com custos e `usage.db`,
  `ia/` com backends, modelos, motor e conferência, gravação em `saidas/`, formatação).
- `app/web/`: extração de páginas com o Jina e relatório da página (`SISTEMA.md`).
- `app/djen/`: comunicações do DJEN e relatório de situação processual (`SISTEMA_DJEN.md`).
- `app/__main__.py` e `app/api.py` só montam as partes ligadas em `PARTES` (padrão: `web,djen`).

`nucleo` não importa `web` nem `djen`, e `web` e `djen` não importam um do outro. O que for
comum vai para o núcleo. Testes em `tests/nucleo/`, `tests/web/` e `tests/djen/`. Os caminhos
citados no `SISTEMA.md` e no `SISTEMA_DJEN.md` são os antigos: o mapa está no D-055.

## Regras que não podem ser quebradas

- **Cota do Jina: 10 milhões de tokens no total, sem renovação.** Testes automatizados nunca
  chamam o Jina de verdade. Use o cache e as fixtures de `experimentos/2026-12-10-sites-teste/raw/`.
  Nunca extraia de novo os 13 sites de teste. Chamadas reais só na Fase 5, até 100 mil tokens no
  total. Para precisar de mais, **pare e pergunte ao usuário**.
- **Limite por página: 170.000 tokens Jina** (`X-Max-Tokens`), decisão do usuário.
- Toda chamada ao Jina passa por `app/web/extracao/jina.py`, toda chamada ao DJEN por
  `app/djen/cliente.py`, e toda chamada à IA por `app/nucleo/ia/backends.py`. Todas registram
  uso e custo em `data/usage.db`. Nenhum outro módulo chama essas APIs diretamente.
- **Modelo de IA nunca fixo no código**: escolha por tarefa em `config/modelos.yaml`
  (SISTEMA_DJEN.md, seção 4).
- **Dados pessoais (o repositório é público):** respostas reais do DJEN/DataJud só em `data/` e
  `saidas/`. Testes usam as fixtures sintéticas de `tests/fixtures/djen/`. Nada de nomes de
  partes, advogados, OABs ou números de processo reais em código, testes, `experimentos/`,
  `DECISOES.md` ou mensagens de commit. Confira `git diff --cached` antes de cada commit.
- **DJEN:** respeite o ritmo (máx. ~18 requisições/minuto, espera de 60 s em 429). Na Fase 7, no
  máximo 15 requisições ao vivo; na Fase 9, no máximo 60.
- **Segredos:** chaves só no `.env` (que está no `.gitignore`). Nunca imprima, logue, comite ou
  copie o valor de `JINA_API_KEY` ou `ANTHROPIC_API_KEY`. Para checar se existe:
  `grep -c '^JINA_API_KEY=jina_' .env`.
- **Registre cada decisão em `DECISOES.md` na hora em que for tomada**, antes de seguir:
  biblioteca escolhida, mudança de prompt, tratamento de um caso difícil, desvio do `SISTEMA.md`,
  limite ajustado etc. Cada chamada real ao Jina vai também para o log de consumo desse arquivo.
- Não avance de fase com teste falhando. Commit ao fim de cada fase: `fase N: <resumo>`.
- **Commits e PRs sem marca d'água:** não adicione `Co-Authored-By`, "Generated with Claude
  Code", emoji 🤖, link de sessão nem qualquer menção a IA na mensagem de commit ou na descrição
  de PR. A mensagem é só `fase N: <resumo>` (e corpo opcional sobre o que mudou). Reforçado por
  `.claude/settings.json` (`attribution` vazio).
- Não implemente o que está fora do escopo (WhatsApp, login, map-reduce, DataJud, cálculo de
  data-limite de prazo). Anote em "Próximas etapas" do `SISTEMA.md`/`SISTEMA_DJEN.md`, se surgir algo.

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
.venv/bin/python -m app djen processo <numero> [--sem-ia]          # Fases 7-8 (SISTEMA_DJEN.md, seção 8)
.venv/bin/python -m app djen oab <numero> <uf> [--desde AAAA-MM-DD]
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
