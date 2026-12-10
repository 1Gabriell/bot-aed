# Experimento: Jina Reader + subagente de insights

Data: 2026-12-09. Medição real, uma execução por combinação (n=1).

Fluxo testado: **URL → Jina Reader (markdown) → subagente que extrai os insights principais**.

## Como reproduzir

```bash
python3 1_extrair_jina.py        # extrai as páginas e grava jina_resultados.json + paginas/*.md
python3 2_subagente_insights.py  # roda o subagente (Haiku e Sonnet) e grava subagente_resultados.json + runs/
python3 3_relatorio.py           # gera as tabelas abaixo
```

- O Jina foi chamado **sem chave** (limite de 20 req/min). Segundo a documentação, a contagem
  é a mesma com chave ("conta os tokens da resposta"). **Pendente:** confirmar no painel do Jina
  depois da primeira chamada com a chave.
- O subagente rodou com `claude -p` na assinatura, com prompt de sistema próprio e sem
  ferramentas (`--tools ""`). Isso deixa a chamada quase igual a uma chamada direta à API: o
  overhead medido com documento vazio foi de ~860 tokens, que são basicamente o nosso prompt.
- Os custos recalculados com `precos.py` bateram **exatamente** com o `total_cost_usd` do
  Claude Code nas 8 execuções e na execução com subagente real.

## 1. Onde o Jina informa o consumo

Com `Accept: application/json`, o mesmo número aparece em três lugares:

- cabeçalho HTTP `x-usage-tokens`
- `data.usage.tokens` (e `meta.usage`, com `outputTokens`, `measuredTokens`, `scaledTokens`)

O Jina cobra pelos tokens do **conteúdo que devolve**. Preço de referência: US$ 50 por
1 bilhão de tokens (US$ 0,05/milhão); US$ 500 por 11 bilhões (US$ 0,045/milhão). A chave nova
vem com 10 milhões de tokens grátis para uso não comercial. Esses valores foram confirmados em
várias fontes secundárias (nov–dez/2026); **conferir no painel do Jina**.

Cabeçalhos úteis para controlar custo:
- `X-Max-Tokens`: corta o conteúdo devolvido em N tokens.
- `X-Token-Budget`: rejeita a requisição se o custo passar de N tokens.
- `X-Target-Selector` / `X-Remove-Selector`: extrair só a parte relevante da página.

## 2. Tokens do Jina não são tokens do Claude

| Página | Caracteres | Tokens Jina | Tokens Claude (doc) | Claude/Jina | Caracteres/token Claude |
|---|---|---|---|---|---|
| wikipedia_cdc | 14.668 | 4.550 | 7.353 | 1,62x | 1,99 |
| lei_14181_superendividamento | 19.014 | 5.365 | 7.750 | 1,44x | 2,45 |
| planalto_cdc_compilado | 91.793 | 27.642 | 39.493 | 1,43x | 2,32 |

**O mesmo texto em português dá 1,4x a 1,6x mais tokens no Claude do que o Jina informa.**
Para estimar o custo do subagente a partir do número do Jina, usar ~1,5x (ou medir).
Na saída, cerca de 300 palavras em português deram 800–1.000 tokens (~2,7–3 tokens por palavra).

## 3. Custo por página

"Via API sem cache" é o custo estimado do bot chamando a API direto, com toda a entrada pelo
preço normal. É o cenário certo para o subagente: cada página é diferente, então o cache não
ajuda no documento. "Medido no Claude Code" sai mais caro porque o Claude Code grava toda a
entrada em cache de 1h, que custa **2x** o preço normal.

| Modelo | Página | Jina | Subagente (API, sem cache) | Medido no Claude Code | **Total pipeline (API)** | **Por 1.000 páginas** |
|---|---|---|---|---|---|---|
| Haiku 5.5 | wikipedia_cdc | 0,00023 | 0,00121 | 0,00203 | **0,00144** | **1,44** |
| Haiku 5.5 | lei_14181 | 0,00027 | 0,00128 | 0,00214 | **0,00154** | **1,54** |
| Haiku 5.5 | planalto_cdc | 0,00138 | 0,00445 | 0,00849 | **0,00583** | **5,83** |
| Sonnet 5.5 | wikipedia_cdc | 0,00023 | 0,02519 | 0,04158 | **0,02542** | **25,42** |
| Sonnet 5.5 | lei_14181 | 0,00027 | 0,02757 | 0,04476 | **0,02784** | **27,84** |
| Sonnet 5.5 | planalto_cdc | 0,00138 | 0,09005 | 0,17072 | **0,09143** | **91,43** |

(valores em US$)

Leituras:
- **O Jina é a parte barata.** Com Sonnet ele representa 1–1,5% do custo do pipeline; com
  Haiku, de 16% a 24%.
- **O subagente em Haiku custa ~20x menos que em Sonnet** (pipeline completo: 16–18x). Para "resumir o principal da página",
  vale começar com Haiku e só subir de modelo se a qualidade não servir (comparar as respostas
  em `runs/`).
- **O tamanho da página manda no custo.** A lei compilada (~92 mil caracteres) custa 3–4x uma
  página média. `X-Max-Tokens` ou `X-Target-Selector` no Jina cortam isso na origem.
- A instrução "no máximo 300 palavras" foi seguida pelo Haiku (280–304) e ultrapassada pelo
  Sonnet em uma das páginas (384). Para limitar o custo de saída, usar também `max_tokens` na
  chamada.

## 4. O mesmo trabalho com um subagente real do Claude Code

Agente principal (Sonnet 5.5) disparando um subagente `general-purpose` pela ferramenta `Agent`
para ler `lei_14181` e devolver os insights:

| Agente | Chamadas | Entrada total | Saída | Custo US$ |
|---|---|---|---|---|
| principal | 3 | 70.379 | 1.502 | 0,08249 |
| subagente | 2 | 41.125 | 1.152 | 0,07798 |
| **total** | 5 | | | **0,16047** |

Comparação para a mesma página e o mesmo modelo:

| Forma | Custo US$ | vs. chamada enxuta via API |
|---|---|---|
| Chamada enxuta via API (estimada) | 0,0276 | 1x |
| Chamada enxuta medida no Claude Code (cache 1h) | 0,0448 | 1,6x |
| Principal + subagente do Claude Code | 0,1605 | **5,8x** |

Para onde vai a diferença:
- Cada agente do Claude Code começa com ~15–20 mil tokens de prompt e ferramentas próprios.
- O subagente gasta uma chamada extra só para usar a ferramenta Read e ler o arquivo.
- O agente principal **repete na saída** os ~1.050 tokens da resposta do subagente, pagando
  essa saída duas vezes.
- Metade do custo total (US$ 0,082) é do agente principal, que só coordenou.

## 5. Conclusões para o bot

1. **Subagente = chamada direta à API**, com prompt de sistema próprio, sem ferramentas e com
   `max_tokens`. Orquestrar pelo Claude Code/Agent SDK custa ~6x mais por página.
2. Começar com **Haiku 5.5** para extração de insights: ~US$ 1,50 por 1.000 páginas médias,
   já com o Jina incluído.
3. Registrar Jina e Claude **na mesma árvore de rastreamento** (mesmo `trace_id`, o Jina como
   etapa do subagente) para saber o custo completo por página e por pergunta do usuário.
4. Estimar antes de chamar: `tokens_claude ≈ 1,5 × tokens_jina + ~900` (prompt) para decidir
   o modelo ou cortar o conteúdo antes de mandar ao subagente.
5. Medição de n=1: antes de fechar preço, repetir com 20–50 páginas reais do domínio do bot.
