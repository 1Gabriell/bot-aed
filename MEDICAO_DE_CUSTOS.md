# Medição de tokens e custos — bot_direito

> Status: referência técnica + plano de implementação do módulo de custos.
> Criado em 2026-12-09. Preços e comportamento do Claude Code verificados nessa data
> (ver seção 9 para como revalidar).

## 1. Objetivo

1. Saber o **custo real em USD** de cada interação do bot (e de cada subagente que ela dispara).
2. Guardar esse histórico para relatórios (por usuário, feature, agente, modelo, dia).
3. Separar o uso de **desenvolvimento** (Claude Code construindo o projeto) do uso do **produto**
   (o bot respondendo usuários) — mesmo que de forma aproximada quando os dois passam pelo Claude Code.

## 2. As três origens de consumo

| Origem (`origin`) | O que é | Quem paga | Precisão da medição |
|---|---|---|---|
| `dev_claude_code` | Claude Code / Hermes construindo o projeto | Assinatura (assento UCL.UFBA, valor fixo) | Exata em tokens; custo é **equivalente em API**, não cobrado |
| `bot_sdk` | Bot rodando sobre Claude Agent SDK / `claude -p` (protótipo) | Assinatura (dev) ou API key (prod) | Exata em tokens, mas inclui o **overhead do Claude Code** (seção 6) |
| `bot_api` | Bot chamando a Messages API direto com API key | API key, por token | **Exata**, é o custo real de produção |

**Recomendação:** o produto final deve ser `bot_api`. A medição que importa para precificar o
produto só é exata nessa origem. `bot_sdk` serve para prototipar; `dev_claude_code` é só
informativo (quanto a construção "valeria" em API).

Regra de armazenamento: **as três origens vão para a mesma tabela, sempre com a coluna
`origin` preenchida**. Nunca somar origens diferentes num relatório sem filtrar.

## 3. De onde vêm os números

### 3.1 O objeto `usage` (toda resposta da Messages API)

```json
"usage": {
  "input_tokens": 2,
  "output_tokens": 69,
  "cache_creation_input_tokens": 14916,
  "cache_read_input_tokens": 0,
  "cache_creation": {
    "ephemeral_5m_input_tokens": 14916,
    "ephemeral_1h_input_tokens": 0
  },
  "server_tool_use": { "web_search_requests": 0, "web_fetch_requests": 0 },
  "service_tier": "standard",
  "inference_geo": "global"
}
```

- `input_tokens`: entrada **não** cacheada.
- `output_tokens`: saída, incluindo tokens de raciocínio (thinking).
- `cache_creation.ephemeral_5m_input_tokens` / `ephemeral_1h_input_tokens`: gravação no cache,
  com preços diferentes (**sempre usar o detalhamento, não só `cache_creation_input_tokens`**).
- `cache_read_input_tokens`: leitura do cache.
- `server_tool_use`: ferramentas do servidor (busca web), cobradas **por uso**, à parte dos tokens.
- `inference_geo`: `"us"` aplica multiplicador 1.1× em tudo (modelos 4.6+).

### 3.2 Antes de enviar: `POST /v1/messages/count_tokens`

Conta os tokens de entrada de uma requisição sem gerar resposta. Usar para barrar prompts acima
de um orçamento por chamada. Exige API key.

### 3.3 Conferência: Console Anthropic

Uso e custo por API key/workspace em console.anthropic.com. Usar **uma API key por ambiente**
(dev / staging / prod) para reconciliar com o banco local (seção 8).

## 4. Preços (USD por milhão de tokens)

Fonte: https://docs.claude.com/en/docs/about-claude/pricing — consultado em 2026-12-09.

| Modelo | Entrada | Saída | Cache 5min | Cache 1h | Leitura cache |
|---|---|---|---|---|---|
| claude-opus-5-5 | 4.00 | 20.00 | 5.00 | 8.00 | 0.20 |
| claude-sonnet-5-5 | 2.00 | 10.00 | 2.50 | 4.00 | 0.10 |
| claude-haiku-5-5 (prompt ≤ 100k) | 0.10 | 0.50 | 0.125 | 0.20 | 0.01 |
| claude-haiku-5-5 (prompt > 100k) | 0.50 | 2.50 | 0.625 | 1.00 | 0.05 |

Regras que o cálculo precisa respeitar:

- **Haiku 5.5 tem preço por faixa**: o tamanho do prompt soma `input + cache_creation + cache_read`.
  Se passar de 100.000, a requisição inteira usa a faixa cara (mesmo que parte seja cache).
- `inference_geo == "us"` → multiplicar o custo total por 1.1.
- Leitura de cache: 0.05× da entrada nos modelos 5.5; 0.1× nos demais (já embutido na tabela).
- Claude 4.7+ usa tokenizer que gera ~30% mais tokens que os modelos antigos para o mesmo texto:
  **não estimar tokens por número de caracteres**; medir o `usage` real.
- Definições de tools contam como entrada, mais um prompt de sistema de tool use
  (~286 tokens em Opus/Sonnet 5.5).

**Os preços ficam em arquivo de configuração versionado, não no código:**

```yaml
# config/pricing.yaml
version: "2026-12-09"
source: "https://docs.claude.com/en/docs/about-claude/pricing"
models:
  claude-sonnet-5-5:
    tiers:
      - max_prompt_tokens: null
        input: 2.00
        output: 10.00
        cache_write_5m: 2.50
        cache_write_1h: 4.00
        cache_read: 0.10
  claude-haiku-5-5:
    tiers:
      - max_prompt_tokens: 100000
        input: 0.10
        output: 0.50
        cache_write_5m: 0.125
        cache_write_1h: 0.20
        cache_read: 0.01
      - max_prompt_tokens: null
        input: 0.50
        output: 2.50
        cache_write_5m: 0.625
        cache_write_1h: 1.00
        cache_read: 0.05
  claude-opus-5-5:
    tiers:
      - max_prompt_tokens: null
        input: 4.00
        output: 20.00
        cache_write_5m: 5.00
        cache_write_1h: 8.00
        cache_read: 0.20
multipliers:
  inference_geo_us: 1.1
```

Cada registro guarda `pricing_version`. Com o `usage` bruto salvo, dá para recalcular tudo
se a tabela mudar.

### Jina Reader (extração de páginas)

Medido em `experimentos/2026-12-09-jina-subagente/` (ver `RESULTADOS.md` lá).

- Cobra pelos tokens do **conteúdo devolvido**. Com `Accept: application/json`, o número vem no
  cabeçalho `x-usage-tokens` e em `data.usage.tokens`.
- Preço de referência: US$ 0,05 por milhão (pacote de US$ 50 por 1 bilhão); US$ 0,045 por milhão
  no pacote de US$ 500. A chave nova vem com 10 milhões grátis (uso não comercial). Conferir no painel.
- **Tokens Jina ≠ tokens Claude**: o mesmo texto em português deu 1,4–1,6x mais tokens no Claude.
  Estimativa: `tokens_claude ≈ 1,5 × tokens_jina + tokens do prompt do subagente`.
- Controle de custo na origem: `X-Max-Tokens` (corta o conteúdo), `X-Token-Budget` (rejeita se
  passar), `X-Target-Selector` / `X-Remove-Selector` (só a parte útil da página).

```yaml
# config/pricing.yaml (continuação)
external:
  jina_reader:
    unit: tokens
    usd_per_million: 0.05
    source: "jina.ai/api-dashboard (pacote US$ 50 / 1B tokens)"
```

### Fórmula

```
prompt_tokens = input + cache_write_5m + cache_write_1h + cache_read   # para escolher a faixa
custo = ( input          × preço.input
        + output         × preço.output
        + cache_write_5m × preço.cache_write_5m
        + cache_write_1h × preço.cache_write_1h
        + cache_read     × preço.cache_read ) / 1_000_000
custo × 1.1 se inference_geo == "us"
+ custo de server tools (buscas web) pela tabela de tools
```

Essa fórmula foi validada contra o `total_cost_usd` do Claude Code com diferença zero
(ver `experimentos/2026-12-09-subagente-claude-code/verificar.py`).

## 5. Subagentes: dá para medir? Sim, nos dois cenários

O que importa é que **cada chamada à API carregue a identidade de quem a fez**
(qual agente, filho de quem, dentro de qual interação do usuário). Com isso o custo de
cada subagente sai por soma e o custo de uma árvore inteira sai por consulta recursiva.

### 5.1 Modelo de identificação (vale para qualquer origem)

| Campo | Significado |
|---|---|
| `trace_id` | Uma interação do usuário (pergunta → resposta final). Agrupa tudo. |
| `agent_run_id` | Uma execução de agente (orquestrador ou subagente). Pode ter N chamadas (loop de tools). |
| `parent_agent_run_id` | Quem disparou esse agente. `NULL` = agente raiz. |
| `agent_name` | Papel do agente (`orquestrador`, `pesquisa_legislacao`, `redator`...). |
| `depth` | 0 = raiz, 1 = subagente, 2 = sub-subagente. |
| `message_id` | `id` da resposta da API. **Chave de deduplicação.** |

### 5.2 Cenário recomendado: bot chamando a API direto (`bot_api`)

Aqui "subagente" é código nosso: uma função que chama a API com seu próprio prompt de sistema,
modelo e tools. Medir é trivial porque **toda chamada passa pelo mesmo wrapper**. O contexto do
agente é propagado com `contextvars`, então funciona com `asyncio.gather` (subagentes em paralelo)
sem passar ids manualmente.

```python
# app/usage/context.py
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, replace
from contextlib import asynccontextmanager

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
async def trace(user_id: str, feature: str, agent_name: str = "orquestrador"):
    ctx = AgentCtx(uuid.uuid4().hex, uuid.uuid4().hex, None, agent_name, 0, user_id, feature)
    token = _ctx.set(ctx)
    try:
        yield ctx
    finally:
        _ctx.reset(token)

@asynccontextmanager
async def subagent(agent_name: str):
    parent = _ctx.get()
    if parent is None:
        raise RuntimeError("subagent() fora de um trace()")
    ctx = replace(parent, agent_run_id=uuid.uuid4().hex,
                  parent_agent_run_id=parent.agent_run_id,
                  agent_name=agent_name, depth=parent.depth + 1)
    token = _ctx.set(ctx)
    try:
        yield ctx
    finally:
        _ctx.reset(token)
```

```python
# app/usage/client.py  (esboço; o único lugar do código que chama a API)
async def create_message(**kwargs):
    ctx = current()
    t0 = time.monotonic()
    try:
        resp = await anthropic_client.messages.create(**kwargs)
    except Exception as e:
        recorder.record_error(ctx, kwargs.get("model"), e, time.monotonic() - t0)
        raise
    recorder.record(origin="bot_api", ctx=ctx, model=resp.model,
                    message_id=resp.id, usage=resp.usage.model_dump(),
                    latency_ms=int((time.monotonic() - t0) * 1000))
    return resp
```

Uso:

```python
async with trace(user_id="u123", feature="consulta"):
    async with subagent("pesquisa_legislacao"):
        leis = await pesquisar(pergunta)           # N chamadas, todas atribuídas a esse subagente
    async with subagent("pesquisa_jurisprudencia"):
        juris = await pesquisar_juris(pergunta)
    resposta = await redigir(pergunta, leis, juris)  # atribuída ao orquestrador
```

Regras:
- **Proibido** chamar `anthropic_client.messages.*` fora do wrapper (checar em teste/lint).
- Em streaming, gravar o `usage` do evento final (`message_delta`), não os parciais.
- Chamada que falhou depois de consumir tokens (ex.: timeout no meio do stream) deve ser gravada
  com `status="error"` e o usage parcial que houver.

### 5.3 Cenário protótipo: bot sobre Agent SDK / `claude -p` (`bot_sdk`)

Verificado em experimento real em 2026-12-09 (Claude Code 2.1.337, `claude-haiku-5-5`,
um subagente disparado pela ferramenta `Agent`). Dados em
`experimentos/2026-12-09-subagente-claude-code/`.

**Como identificar o subagente:**

- No stream (`--output-format stream-json --verbose`): mensagens do subagente têm
  `parent_tool_use_id` = id do `tool_use` que o criou. As do agente principal têm `null`.
- Eventos `system/task_started` e `system/task_notification` trazem `task_id`, `tool_use_id`,
  `subagent_type`, `spawn_depth` e um resumo `usage.total_tokens`.
- No disco: o transcript principal fica em
  `~/.claude/projects/<projeto>/<session_id>.jsonl` e cada subagente em
  `~/.claude/projects/<projeto>/<session_id>/subagents/agent-<agentId>.jsonl`,
  com `isSidechain: true` e `agentId`.

**Resultado do experimento:**

| Agente | Chamadas | Saída | Cache gravado | Cache lido | Custo equivalente |
|---|---|---|---|---|---|
| principal | 3 | 346 | 14.984 (1h) | 56.055 | US$ 0,00373 (66%) |
| subagente | 1 | 69 | 14.916 (5min) | 0 | US$ 0,00190 (34%) |
| **total** | 4 | 415 | 29.900 | 56.055 | **US$ 0,00563** (= `total_cost_usd`) |

Para uma tarefa trivial ("responda ok"), o subagente custou um terço do total, e quase tudo é
overhead: ele começa um contexto novo de ~15 mil tokens sem aproveitar o cache do principal.

**Armadilhas encontradas (o código de importação precisa tratar):**

1. **Deduplicar por `message.id`.** Uma resposta com `thinking` + `text` (ou várias `tool_use`)
   vira várias linhas com o mesmo `id` e o **mesmo** `usage`. Somar sem deduplicar conta 2-3×.
2. **No stream, o `usage` das mensagens `assistant` é parcial.** O `output_tokens` aparece
   subcontado (ex.: 6 no stream contra 69 no transcript). Para saída, usar o transcript em disco,
   o `result.modelUsage` ou o `usage` do evento `result`.
3. **`result.usage` conta só o agente principal.** O total com subagentes está em
   `result.modelUsage` e `result.total_cost_usd`.
4. **Pode haver mais de um evento `result`** (subagente em background provoca um novo turno).
   `total_cost_usd` e `modelUsage` são **cumulativos**: usar o **último**.
5. O cache do principal foi gravado com TTL de 1h e o do subagente com 5min: por isso é preciso
   usar `cache_creation.ephemeral_*`, e não um preço único de gravação.

## 6. Separando "uso do Claude" de "uso do bot"

### 6.1 Separação física (exata)

- **Desenvolvimento**: o Claude Code grava tudo em
  `~/.claude/projects/-home-gabri-projetos-bot-direito/` (o caminho do projeto com `/` e `_`
  trocados por `-`). Um importador lê esses transcripts e grava com `origin="dev_claude_code"`.
  Alternativa pronta só para visualização: `npx ccusage@latest daily` (ferramenta da comunidade).
- **Bot**: só o wrapper da seção 5.2 grava `origin="bot_api"`. Nada do Claude Code passa por ele.
- **Produção**: API key exclusiva do bot. O que aparecer no Console nessa key é bot, por definição.

### 6.2 Quando o bot roda sobre o Claude Code (`bot_sdk`): separação aproximada

O custo medido mistura **payload do bot** (nosso prompt de sistema, contexto, pergunta, resposta)
com **overhead do Claude Code** (prompt de sistema dele, definições das ferramentas internas,
voltas extras de agente).

Baseline medido em 2026-12-09 com prompt trivial:

| Contexto | Tokens de entrada da primeira chamada |
|---|---|
| Agente principal (`claude -p`, ferramentas padrão) | ~21.000 (10.264 lidos + 10.996 gravados) |
| Subagente `general-purpose` | ~14.900 (contexto novo, sem cache) |

**Método A: subtrair o baseline (aproximado, sem API key)**

1. Calibrar: rodar a mesma configuração do SDK (mesmo modelo, mesmas tools, mesmo prompt de
   sistema) com um prompt vazio/trivial 5×. Guardar a média de entrada por chamada para o
   principal e para cada tipo de subagente em `config/overhead_baseline.yaml`.
2. Para cada chamada real: `entrada_bot ≈ entrada_total − baseline_do_agente`.
   A saída é quase toda do bot (o overhead de saída é pequeno).
3. Estimar o custo do bot com esses tokens, assumindo que ele rodaria via API direto.
   **Atenção ao cache:** via API o nosso prompt de sistema também seria cacheado. Estimar com
   a mesma proporção de cache observada, não com tudo pelo preço cheio.
4. Gravar como `cost_bot_estimated_usd`, ao lado do `cost_usd` medido. Nunca sobrescrever.

Limitações: o baseline muda com versão do Claude Code, tools habilitadas e CLAUDE.md carregado.
**Recalibrar sempre que o Claude Code for atualizado** (gravar `claude_code_version` junto).

**Método B: reexecução pela API (exato, recomendado antes de decidir preço do produto)**

Pegar uma amostra de interações reais (ex.: 50), montar exatamente as mensagens que o bot
mandaria e rodar pela API com API key de teste. Com Haiku 5.5 ou Sonnet 5.5 isso custa centavos.
Esse número é o que vale para projetar custo por usuário.

**Para reduzir o overhead do `bot_sdk`:** prompt de sistema próprio (substituindo o do
Claude Code), só as tools necessárias, e evitar subagentes do Claude Code para tarefas simples
(cada um paga ~15k tokens de contexto novo).

## 7. Armazenamento

SQLite no MVP (`data/usage.db`), com schema compatível com Postgres.

```sql
CREATE TABLE llm_calls (
    id                    INTEGER PRIMARY KEY,
    ts                    TEXT    NOT NULL,              -- ISO 8601 UTC
    origin                TEXT    NOT NULL CHECK (origin IN ('bot_api','bot_sdk','dev_claude_code')),
    environment           TEXT    NOT NULL DEFAULT 'dev', -- dev | staging | prod
    -- identidade
    trace_id              TEXT,
    agent_run_id          TEXT,
    parent_agent_run_id   TEXT,
    agent_name            TEXT,
    depth                 INTEGER NOT NULL DEFAULT 0,
    user_id               TEXT,
    conversation_id       TEXT,
    feature               TEXT,
    session_id            TEXT,                          -- sessão do Claude Code (bot_sdk / dev)
    claude_code_version   TEXT,
    -- chamada
    model                 TEXT    NOT NULL,
    message_id            TEXT,                          -- id da resposta da API
    status                TEXT    NOT NULL DEFAULT 'ok', -- ok | error
    error                 TEXT,
    latency_ms            INTEGER,
    -- tokens
    input_tokens          INTEGER NOT NULL DEFAULT 0,
    output_tokens         INTEGER NOT NULL DEFAULT 0,
    cache_write_5m_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_1h_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens     INTEGER NOT NULL DEFAULT 0,
    web_search_requests   INTEGER NOT NULL DEFAULT 0,
    inference_geo         TEXT,
    service_tier          TEXT,
    usage_json            TEXT    NOT NULL,              -- usage bruto, para recalcular
    -- custo
    pricing_version       TEXT    NOT NULL,
    cost_usd              REAL    NOT NULL,
    cost_bot_estimated_usd REAL,                         -- só bot_sdk (seção 6.2)
    UNIQUE (origin, message_id)                          -- deduplicação
);
CREATE INDEX ix_calls_trace ON llm_calls(trace_id);
CREATE INDEX ix_calls_ts    ON llm_calls(ts);
CREATE INDEX ix_calls_user  ON llm_calls(user_id, ts);

-- Chamadas a serviços externos cobrados por uso (Jina Reader, buscas etc.)
CREATE TABLE external_calls (
    id                  INTEGER PRIMARY KEY,
    ts                  TEXT    NOT NULL,
    environment         TEXT    NOT NULL DEFAULT 'dev',
    provider            TEXT    NOT NULL,              -- 'jina_reader' | 'jina_search' | ...
    trace_id            TEXT,                          -- mesma árvore das llm_calls
    agent_run_id        TEXT,                          -- agente que pediu a extração
    agent_name          TEXT,
    user_id             TEXT,
    target              TEXT,                          -- URL extraída / consulta
    status              TEXT    NOT NULL DEFAULT 'ok',
    http_status         INTEGER,
    latency_ms          INTEGER,
    units               INTEGER NOT NULL,              -- tokens Jina (x-usage-tokens)
    content_chars       INTEGER,
    usage_json          TEXT,
    pricing_version     TEXT    NOT NULL,
    cost_usd            REAL    NOT NULL
);
CREATE INDEX ix_ext_trace ON external_calls(trace_id);
```

Custo completo de uma interação = `SUM(llm_calls.cost_usd) + SUM(external_calls.cost_usd)`
pelo mesmo `trace_id`.

Gravação: síncrona e barata no MVP (SQLite com WAL). Se virar gargalo, fila em memória com
flush periódico, sem perder registros de erro.

## 8. Relatórios e reconciliação

```sql
-- Custo por origem no mês (nunca misturar origens sem esse GROUP BY)
SELECT origin, environment, COUNT(*) chamadas, ROUND(SUM(cost_usd), 4) usd
FROM llm_calls WHERE ts >= date('now','start of month')
GROUP BY origin, environment;

-- Custo médio por interação do bot e por feature
SELECT feature, COUNT(DISTINCT trace_id) interacoes,
       ROUND(SUM(cost_usd) / COUNT(DISTINCT trace_id), 5) usd_por_interacao
FROM llm_calls WHERE origin = 'bot_api'
GROUP BY feature;

-- Quanto cada tipo de agente pesa (orquestrador vs subagentes)
SELECT agent_name, depth, COUNT(*) chamadas, ROUND(SUM(cost_usd), 4) usd,
       ROUND(100.0 * SUM(cost_usd) / (SELECT SUM(cost_usd) FROM llm_calls WHERE origin='bot_api'), 1) pct
FROM llm_calls WHERE origin = 'bot_api'
GROUP BY agent_name, depth ORDER BY usd DESC;

-- Custo de uma árvore de agentes (agente + todos os descendentes)
WITH RECURSIVE arvore(agent_run_id) AS (
    SELECT :agent_run_id
    UNION
    SELECT c.agent_run_id FROM llm_calls c
    JOIN arvore a ON c.parent_agent_run_id = a.agent_run_id
)
SELECT ROUND(SUM(cost_usd), 6) FROM llm_calls WHERE agent_run_id IN (SELECT agent_run_id FROM arvore);

-- Eficiência de cache
SELECT model,
       ROUND(1.0 * SUM(cache_read_tokens) /
             NULLIF(SUM(input_tokens + cache_read_tokens + cache_write_5m_tokens + cache_write_1h_tokens), 0), 3) taxa_cache
FROM llm_calls WHERE origin = 'bot_api' GROUP BY model;
```

Endpoint no MVP: `GET /admin/costs?from=&to=&group_by=origin|feature|agent|user|model|day`
(protegido; fora do chat público).

Reconciliação: uma vez por semana, comparar o total `bot_api` + `environment` com o custo da API
key correspondente no Console. Diferença acima de 2% indica chamada fora do wrapper, preço
desatualizado ou gravação perdida.

## 9. Como revalidar este documento

- Preços: reler a página de pricing e atualizar `config/pricing.yaml` com nova `version`.
- Comportamento do Claude Code (campos do stream e do transcript): rodar de novo o comando do
  experimento e o `verificar.py`:

  ```bash
  cd <pasta vazia>
  claude -p "Use the Task tool to launch a general-purpose subagent with the prompt: 'Reply with exactly: subagent ok'. Then reply with exactly: main ok" \
    --model haiku --output-format stream-json --verbose --max-turns 4 > stream.jsonl
  # copiar ~/.claude/projects/<pasta>/<session>.jsonl e <session>/subagents/*.jsonl para transcripts/
  python3 verificar.py   # tem que imprimir "OK"
  ```

## 10. Tarefas de implementação (para o Claude Code)

Escopo: **somente o módulo de medição**. Não implementar lógica jurídica.

- [ ] `app/usage/pricing.py`: carregar `config/pricing.yaml`, escolher a faixa pelo tamanho do
      prompt, aplicar multiplicador de `inference_geo`, função `cost(model, usage) -> Decimal`.
      Erro explícito para modelo desconhecido (não assumir preço).
- [ ] Teste: usando os transcripts de `experimentos/2026-12-09-subagente-claude-code/`, a soma
      deduplicada tem que dar exatamente US$ 0,00563035 (mesmo valor do `verificar.py`).
- [ ] Testes de faixa do Haiku (99.999 e 100.001 tokens de prompt) e de `inference_geo="us"`.
- [ ] `app/usage/context.py`: `trace()` e `subagent()` com `contextvars` (seção 5.2).
      Teste com dois subagentes em `asyncio.gather` gravando o pai correto.
- [ ] `app/usage/client.py`: wrapper único da Messages API (normal e streaming) que grava cada
      chamada, inclusive erros.
- [ ] `app/usage/store.py`: schema da seção 7, gravação idempotente por `(origin, message_id)`.
- [ ] `app/usage/import_claude_code.py`: importar transcripts de `~/.claude/projects/<projeto>/`
      (principal + `subagents/`), deduplicar por `message.id`, `origin` configurável
      (`dev_claude_code` ou `bot_sdk`), `agent_name` a partir de `isSidechain`/`agentId`
      e do `.meta.json`.
- [ ] `app/usage/jina.py`: wrapper único do Jina Reader (`Accept: application/json`,
      `X-Max-Tokens` configurável), grava em `external_calls` com o contexto do agente atual.
      Chave em `JINA_API_KEY` (arquivo `.env`, nunca no código).
- [ ] Subagente de insights: chamada direta à API com prompt de sistema próprio, sem tools e
      com `max_tokens`. Modelo inicial `claude-haiku-5-5` (ver resultados do experimento Jina).
- [ ] `GET /admin/costs` com os agrupamentos da seção 8, somando `llm_calls` + `external_calls`.
- [ ] Teste de arquitetura: nenhum módulo fora de `app/usage/client.py` chama
      `messages.create`/`messages.stream`.

## 11. Decisões em aberto

- Moeda dos relatórios: só USD, ou também BRL (com qual fonte de câmbio e em que data)?
- Retenção: por quanto tempo guardar `usage_json` e `user_id` (LGPD)?
- Limite de gasto por usuário/dia no bot: bloquear, degradar para Haiku, ou só alertar?
- Produção usa `inference_geo="us"` (+10%) ou `global`?
