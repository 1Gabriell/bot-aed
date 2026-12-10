# DECISOES.md — Registro de decisões

Registre aqui **toda** decisão no momento em que for tomada, inclusive as pequenas: escolha de
biblioteca, mudança de prompt, caso difícil tratado de um jeito específico, desvio do
`SISTEMA.md`, limite ajustado. Entradas novas vão no **final** da seção "Decisões", com o próximo
número. Não apague decisões antigas: se uma mudar, crie outra e marque a antiga como
"Substituída por D-0XX".

Formato:

```
### D-0XX — Título curto
- Data: AAAA-MM-DD   | Fase: N   | Autor: Claude Code / usuário / Hermes
- Status: aceita | substituída por D-0YY | pendente de confirmação
- Contexto: qual problema ou pergunta apareceu.
- Decisão: o que foi decidido.
- Alternativas consideradas: o que foi descartado e por quê.
- Evidência: arquivo, teste, medição ou link que sustenta a decisão.
```

---

## Decisões

### D-001 — Stack: Python 3.14 do sistema + FastAPI + venv
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Contexto: escolher a base do sistema.
- Decisão: Python 3.14.4 (`/usr/bin/python3`), `.venv` local, FastAPI, httpx, SDK `anthropic`,
  Pydantic v2, pytest + respx. Dependências em `requirements.txt`.
- Alternativas consideradas: Node/TypeScript (o usuário escolheu Python); `uv` (não instalado,
  desnecessário).
- Evidência: instalação de `requirements.txt` testada num venv do 3.14.4 em 2026-12-10. O
  `python3` do PATH é o do Hermes: usar `/usr/bin/python3`.

### D-002 — Extração com Jina Reader em modo JSON
- Data: 2026-12-09 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Contexto: transformar páginas em texto adequado para a IA.
- Decisão: `GET https://r.jina.ai/<url>` com `Accept: application/json`. Consumo lido de
  `x-usage-tokens` / `data.usage.tokens`.
- Evidência: `experimentos/2026-12-09-jina-subagente/`, `experimentos/2026-12-10-sites-teste/`.
  Nomes dos cabeçalhos conferidos em `docs/jina_openapi.json` (versão 0.5.0).

### D-003 — Limite de 170.000 tokens Jina por página
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário
- Status: aceita
- Contexto: proteger a cota de 10 milhões de tokens.
- Decisão: `X-Max-Tokens: 170000` em toda chamada (configurável por `JINA_MAX_TOKENS_POR_PAGINA`).
- Evidência: a maior página testada (Wikipedia "Brasil") teve 163.440 tokens.

### D-004 — Orçamento total do Jina com guarda rígida
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Contexto: a chave tem 10.000.000 de tokens, sem renovação.
- Decisão: limite rígido de 9.500.000 (margem de 500 mil); máximo de 200.000 por execução; a
  guarda reserva 170 mil (pior caso) antes de cada chamada; testes nunca usam rede; cache local
  obrigatório; máximo de 100 mil tokens em chamadas reais durante toda a construção.
- Evidência: `SISTEMA.md` seção 5.

### D-005 — Imagens removidas; rodapé mantido
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: páginas como a da Amazon trazem muito ruído (25.801 tokens).
- Decisão: `X-Retain-Images: none`. **Não** remover `footer`/`header` com seletores.
- Alternativas consideradas: `X-Remove-Selector: nav, footer, header` (descartado porque razão
  social, CNPJ e endereço costumam estar no rodapé).

### D-006 — Detecção de extração insuficiente e uma nova tentativa
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: o Mercado Livre devolveu 72 tokens (só o aviso de cookies), com alerta do Jina sobre shadow DOM.
- Decisão: insuficiente se < 150 tokens, ou < 400 caracteres úteis, ou só aviso de
  cookies/erro/captcha. Uma nova tentativa com `X-With-Shadow-Dom: true` + `X-Engine: browser`.
  Se falhar de novo, relatório de falha **sem chamar a IA**.
- Evidência: `experimentos/2026-12-10-sites-teste/raw/mercadolivre_com_br.json`.

### D-007 — Subagente é uma chamada direta, não um subagente do Claude Code
- Data: 2026-12-09 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: como implementar o "subagente" que tira os insights da página.
- Decisão: uma chamada ao modelo, com prompt de sistema próprio, sem ferramentas.
- Alternativas consideradas: subagente do Claude Code / Agent SDK, que saiu 5,8x mais caro na
  mesma página (US$ 0,160 contra US$ 0,028).
- Evidência: `experimentos/2026-12-09-jina-subagente/RESULTADOS.md`, seção 4.

### D-008 — Dois backends de IA: `claude_cli` (desenvolvimento) e `anthropic_api` (produção)
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: ainda não há `ANTHROPIC_API_KEY`; o usuário tem assento claude.ai (UCL.UFBA, custo fixo).
- Decisão: interface única; `claude_cli` como padrão agora (`claude -p --system-prompt ...
  --tools "" --output-format json`, `cwd` fora do projeto); `anthropic_api` pronto para produção.
  Custos do `claude_cli` registrados como equivalente em API (o valor informado e o estimado sem cache).
- Alternativas consideradas: reutilizar o token OAuth da assinatura direto na API (descartado:
  sem suporte oficial e contra os termos de uso em produto).
- Observação: produção com usuários deve usar API key, não a assinatura.
- Evidência: `claude -p` dentro de outra sessão (`CLAUDECODE=1`) testado em 2026-12-10; overhead
  com `--tools ""` de cerca de 860 tokens (`experimentos/2026-12-09-jina-subagente/runs/`).

### D-009 — Modelo padrão Haiku 5.5
- Data: 2026-12-09 | Fase: planejamento | Autor: Hermes
- Status: aceita (rever com a comparação da Fase 5)
- Decisão: `claude-haiku-5-5` por padrão; Sonnet 5.5 opcional.
- Evidência: o subagente em Haiku custou cerca de 20x menos (US$ 1,54 contra US$ 27,84 por mil
  páginas médias, com o Jina incluído).

### D-010 — Corte da entrada da IA em ~95 mil tokens estimados
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita (o usuário pode mudar `LLM_MAX_TOKENS_ENTRADA`)
- Contexto: acima de 100 mil tokens de prompt, o Haiku 5.5 cobra 5x mais. A Wikipedia "Brasil"
  teria cerca de 245 mil tokens no Claude.
- Decisão: estimar como `caracteres / 2.0`, cortar no fim de parágrafo e marcar o relatório como
  parcial, com a porcentagem analisada. Map-reduce fica para depois.
- Evidência: 1,99 a 2,45 caracteres por token Claude em português
  (`experimentos/2026-12-09-jina-subagente/RESULTADOS.md`, seção 2).

### D-011 — Saída estruturada: JSON validado, depois Markdown
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: o canal futuro é o WhatsApp; o advogado precisa conferir as informações.
- Decisão: a IA responde em JSON (schema Pydantic), e o sistema gera o `relatorio.md`. Cada
  informação traz um trecho literal, conferido contra a página (antialucinação).

### D-012 — Saídas em pasta por execução, fora do git
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Decisão: `saidas/AAAA-MM-DD/HHMMSS_<slug>/` com `relatorio.md`, `relatorio.json`,
  `conteudo_extraido.md` e `metadados.json`, mais `saidas/indice.csv`. `saidas/` e `data/` ficam
  no `.gitignore`, porque podem conter dados pessoais.

### D-013 — Custos em SQLite conforme MEDICAO_DE_CUSTOS.md
- Data: 2026-12-09 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Decisão: `data/usage.db` com `llm_calls` e `external_calls`; o mesmo `trace_id` por análise;
  preços em `config/pricing.yaml`.

### D-014 — WhatsApp fora do escopo do MVP
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário
- Status: aceita

### D-015 — Cache semeado com os 13 sites de teste
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Contexto: os 13 sites já foram extraídos com a chave (228.067 tokens). Extrair de novo
  desperdiçaria a cota.
- Decisão: `scripts/seed.py` importa `experimentos/2026-12-10-sites-teste/raw/*.json` para o
  cache e grava a semente de consumo. Essas entradas valem para as opções atuais, embora tenham
  sido coletadas sem `X-Max-Tokens` e sem `X-Retain-Images: none`.

---

## Pendências de confirmação

| # | Pergunta | Como confirmar | Resultado |
|---|---|---|---|
| P-1 | O desconto no painel do Jina é igual ao `x-usage-tokens`? | O usuário compara o painel com `python -m app orcamento` | — |
| P-2 | Com `X-Max-Tokens`, o Jina cobra só o conteúdo devolvido? | Comparar o painel antes e depois de uma página grande | — |
| P-3 | A chave do Jina foi colada no chat em 2026-12-10 | Gerar uma chave nova no painel e trocar no `.env` | 2026-12-10: o usuário optou por manter a chave atual (já está no `.env`). Trocar se houver consumo estranho no painel. |
| P-4 | Preço do Jina (US$ 0,05/milhão) veio de fontes secundárias | Conferir no painel do Jina | — |

---

## Log de consumo do Jina (chamadas reais)

| Data | Fase | URL / origem | Tokens | Acumulado | Observação |
|---|---|---|---|---|---|
| 2026-12-09 | experimento | 3 páginas (CDC, Lei 14.181, Wikipedia CDC) | 0 | 0 | sem chave (não conta na cota) |
| 2026-12-10 | experimento | 13 sites de teste | 228.067 | 228.067 | com chave; Wikipedia "Brasil" = 163.440 |
