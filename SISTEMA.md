# SISTEMA.md — Extrator jurídico de páginas web (bot-aed)

> Especificação de construção para o Claude Code. Leia inteiro antes de começar.
> Regras permanentes do projeto: `CLAUDE.md`. Medição de custos: `MEDICAO_DE_CUSTOS.md`.
> Toda decisão tomada durante a construção vai para `DECISOES.md` (formato no próprio arquivo).
>
> **Fases 0 a 5: concluídas. Próximas: Fases 6 a 9 (DJEN, motor de IA genérico, modelos
> trocáveis) em `SISTEMA_DJEN.md`.** Leia também a seção 10 de lá (dados pessoais: o repositório
> é público).
>
> **Estrutura reorganizada depois da Fase 9 (D-055):** o código está em `app/nucleo/`,
> `app/web/` e `app/djen/`. Os caminhos citados abaixo são os da época da construção; o mapa
> antigo → novo está no D-055 do `DECISOES.md`.

## 1. Objetivo

Receber **um link**, extrair o conteúdo da página com o **Jina Reader** e gerar, com IA, um
**relatório apresentável para advogado** com as informações da página que podem ser úteis em
casos (quem é o responsável pelo site, ofertas e condições, termos e políticas, prazos, normas
citadas, dados pessoais expostos, pontos de atenção). Cada execução grava o relatório numa pasta
e registra quantos tokens e quanto dinheiro (equivalente) custou.

Fora do escopo agora: **WhatsApp** (será o canal futuro, então a saída precisa ser estruturada e
fácil de converter em mensagem), login de usuários, banco de casos, crawling de vários links.

## 2. Fluxo

```
URL
 └─ 1. validar URL (http/https, tamanho, não é IP privado/localhost)
 └─ 2. cache local? ── sim ─► usa o conteúdo salvo (0 tokens Jina)
 │                   └─ não ─► 3. guarda de orçamento Jina (seção 5) ─► 4. Jina Reader
 └─ 5. verificar qualidade da extração (seção 6.3)
 │      └─ insuficiente ─► 1 nova tentativa com shadow DOM + browser ─► ainda ruim? relatório de FALHA (sem chamar IA)
 └─ 6. preparar entrada da IA (corte em ~95 mil tokens estimados, seção 7.4)
 └─ 7. subagente jurídico (IA) ─► JSON validado
 └─ 8. checar se os trechos citados existem na fonte (antialucinação)
 └─ 9. renderizar relatorio.md + gravar pasta de saída + registrar custos
```

## 3. Ambiente e instalação (verificado em 2026-12-10)

| Item | Situação nesta máquina | Ação |
|---|---|---|
| Ubuntu 26.04 (WSL) | ok | — |
| Python do sistema `/usr/bin/python3` 3.14.4, com `venv`, `ensurepip`, `sqlite3` | ok | usar este Python para o `.venv` |
| `python3` do PATH aponta para o Python interno do Hermes | atenção | **criar o venv com `/usr/bin/python3`**, não com `python3` |
| git 2.53 | ok | `git init` na Fase 0 |
| Claude Code 2.1.337 (`claude`), logado por assento claude.ai (UCL.UFBA) | ok | usado como backend de IA no desenvolvimento |
| `claude -p` chamado de dentro de uma sessão do Claude Code (`CLAUDECODE=1`) | testado, funciona | — |
| Pacotes Python | ausentes | `pip install -r requirements.txt` (instalação testada no 3.14.4) |
| `sqlite3` (linha de comando) | ausente | opcional: `sudo apt install sqlite3` (o Python já tem o módulo) |
| `uv` | ausente | não é necessário |

Versões que instalaram no teste: fastapi 0.166, uvicorn 0.56, httpx 0.29, anthropic 2.19,
pydantic 2.14, pydantic-settings 2.16, pyyaml 6.0, pytest 9.2, pytest-asyncio 1.5, respx 0.23.

```bash
cd /home/gabri/projetos/bot-aed
/usr/bin/python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q
```

## 4. Estrutura do projeto

```
bot-aed/
├── CLAUDE.md  SISTEMA.md  DECISOES.md  MEDICAO_DE_CUSTOS.md
├── requirements.txt  .env  .env.example  .gitignore
├── config/
│   └── pricing.yaml                 # preços Anthropic + Jina (MEDICAO_DE_CUSTOS.md seção 4)
├── prompts/
│   └── subagente_juridico_v1.md     # prompt de sistema do subagente (seção 7.2)
├── docs/
│   └── jina_openapi.json            # especificação do Jina Reader (consultar sem gastar tokens)
├── app/
│   ├── __init__.py  __main__.py     # CLI: python -m app ...
│   ├── config.py                    # pydantic-settings, lê .env
│   ├── pipeline.py                  # orquestra o fluxo da seção 2
│   ├── api.py                       # FastAPI
│   ├── extracao/
│   │   ├── jina.py                  # único lugar que chama o Jina
│   │   ├── cache.py                 # cache local por URL
│   │   ├── qualidade.py             # detecção de extração insuficiente
│   │   └── url.py                   # validação de URL
│   ├── ia/
│   │   ├── backends.py              # ClaudeCliBackend e AnthropicApiBackend (mesma interface)
│   │   ├── subagente.py             # monta entrada, chama backend, valida JSON, retry
│   │   └── schema.py                # modelos Pydantic do relatório
│   ├── saida/
│   │   ├── render.py                # JSON -> relatorio.md (e futuramente -> WhatsApp)
│   │   └── gravar.py                # pasta de saída + indice.csv
│   └── usage/
│       ├── pricing.py  context.py  store.py  budget.py   # MEDICAO_DE_CUSTOS.md
├── scripts/
│   └── seed.py                      # importa cache dos 13 sites + semente do consumo Jina
├── tests/
├── data/                            # (git ignora) usage.db, cache_jina/
├── saidas/                          # (git ignora) relatórios gerados
└── experimentos/                    # medições já feitas; NÃO alterar
```

## 5. Orçamento de tokens do Jina — REGRA CRÍTICA

A chave tem **10.000.000 de tokens no total** (cota única, não renova). **228.067 já foram
consumidos** no teste dos 13 sites em 2026-12-10 (`experimentos/2026-12-10-sites-teste/jina_resultados.json`).

| Configuração (`.env`) | Padrão | Significado |
|---|---|---|
| `JINA_MAX_TOKENS_POR_PAGINA` | `170000` | Enviado como `X-Max-Tokens`: o Jina corta o conteúdo nesse tamanho. Decisão do usuário. |
| `JINA_COTA_TOTAL` | `10000000` | Cota da chave. |
| `JINA_LIMITE_TOTAL` | `9500000` | Limite rígido de uso (margem de 500 mil). |
| `JINA_MAX_TOKENS_POR_EXECUCAO` | `200000` | Máximo por processo (uma rodada de testes, um comando CLI, um processo da API). |
| `CACHE_JINA_TTL_DIAS` | `30` | Validade do cache local. |

Guarda de orçamento (`app/usage/budget.py`), verificada **antes** de cada chamada real ao Jina:

```
consumido_total = soma de external_calls.units (provider = 'jina_reader', status 'ok' ou 'erro_cobrado')
se consumido_total + JINA_MAX_TOKENS_POR_PAGINA > JINA_LIMITE_TOTAL  -> recusar (OrcamentoJinaEsgotado)
se consumido_nesta_execucao + JINA_MAX_TOKENS_POR_PAGINA > JINA_MAX_TOKENS_POR_EXECUCAO -> recusar
```

Ou seja: a guarda reserva o pior caso (170 mil) antes de chamar.

Regras para quem constrói (você, Claude Code):

1. **Testes automatizados nunca chamam o Jina de verdade.** Use `respx` e as extrações já salvas
   em `experimentos/2026-12-10-sites-teste/raw/*.json` como fixtures.
2. **Nunca extraia de novo os 13 sites de teste.** O `scripts/seed.py` coloca essas extrações no
   cache local. Só a Wikipedia "Brasil" custou 163.440 tokens.
3. Chamadas reais ao Jina durante toda a construção: **no máximo 100.000 tokens**, só na Fase 5,
   só nas URLs listadas lá. Registre cada uma em `DECISOES.md` (log de consumo).
4. Se precisar de mais tokens que isso, **pare e pergunte ao usuário**.
5. Cada chamada real é gravada em `external_calls` com o valor do cabeçalho `x-usage-tokens`
   (ou `data.usage.tokens`). Chamada que falhou mas devolveu `x-usage-tokens` é gravada com
   status `erro_cobrado`.
6. `python -m app orcamento` mostra: cota, consumido, restante e quanto foi gasto na execução.

Pendências (registrar o resultado em `DECISOES.md` quando o usuário confirmar no painel do Jina):
- O desconto no painel é igual ao `x-usage-tokens`?
- Quando o `X-Max-Tokens` corta a página, cobra-se só o conteúdo devolvido?

## 6. Extração (Jina Reader)

### 6.1 Chamada

`GET https://r.jina.ai/<url>` com os cabeçalhos abaixo. Nomes conferidos em `docs/jina_openapi.json`.

| Cabeçalho | Valor | Motivo |
|---|---|---|
| `Authorization` | `Bearer $JINA_API_KEY` | chave (nunca logar) |
| `Accept` | `application/json` | resposta com `data.content`, `data.usage.tokens`, `data.title`, `data.warning` |
| `X-Max-Tokens` | `170000` | limite por página (seção 5) |
| `X-Retain-Images` | `none` | imagens não ajudam no relatório e gastam tokens |
| `X-Timeout` | `60` | páginas lentas |

**Não** usar `X-Remove-Selector` para tirar `footer`: razão social, CNPJ e endereço costumam
estar no rodapé, e são justamente as informações mais úteis para o advogado.

Timeout do cliente HTTP: 180 s. Erros 429/5xx: no máximo 1 nova tentativa, com espera de 5 s
(e passando de novo pela guarda de orçamento).

### 6.2 Cache local

`data/cache_jina/<sha256 da URL normalizada>.json` com a resposta completa, a data da coleta e
as opções usadas. Opções diferentes (ex.: shadow DOM) = chave de cache diferente. A flag
`--sem-cache` força uma nova extração, mas continua passando pela guarda de orçamento.

`scripts/seed.py` (idempotente):
- importa `experimentos/2026-12-10-sites-teste/raw/*.json` para o cache, com a data de coleta
  2026-12-10 e as opções padrão daquela coleta (sem `X-Max-Tokens` e sem `X-Retain-Images`).
  Essas entradas devem valer para as opções atuais, para não gastar tokens de novo: registrar
  essa exceção em `DECISOES.md`.
- grava em `external_calls` uma linha de semente: `provider='jina_reader'`,
  `target='seed:experimentos/2026-12-10-sites-teste'`, `units=228067`, `status='ok'`.

### 6.3 Qualidade da extração (casos já observados)

Medido nos 13 sites (`experimentos/2026-12-10-sites-teste/`):

| Site | Tokens Jina | Situação | Tratamento esperado |
|---|---|---|---|
| example.com | 341 | ok, página mínima | relatório curto, relevância "nenhuma" |
| books.toscrape.com | 2.681 | ok, catálogo com preços | extrair ofertas e preços |
| quotes.toscrape.com | 429 | ok | — |
| scrapethissite.com/pages/simple | 7.651 | ok, tabela de países | — |
| quotes.toscrape.com/js | 251 | **ok mesmo sendo JavaScript** | — |
| webscraper.io e-commerce allinone | 312 | ok, produtos e preços | — |
| webscraper.io e-commerce ajax | 321 | ok | — |
| pt.wikipedia.org/wiki/Brasil | **163.440** (493 mil caracteres) | **página gigante** | cabe nos 170 mil; corte na entrada da IA (seção 7.4) e relatório "parcial" |
| gov.br/pt-br | 5.402 | ok, órgão público | — |
| ibge.gov.br | 16.931 | ok | — |
| python.org/about | 4.435 | ok, em inglês | relatório em português mesmo assim |
| mercadolivre.com.br | **72** | **falhou**: só o aviso de cookies; o Jina avisou sobre shadow DOM | detectar e tentar de novo (abaixo) |
| amazon.com.br | 25.801 | ok, mas muito ruído de menu/navegação | relatório deve focar no conteúdo útil; ruído vai para "limitações" |

Regras de `qualidade.py`, que devolve `ok | insuficiente`, com o motivo:
- `insuficiente` se `tokens < 150`, **ou** se o texto, sem links e espaços, tiver menos de 400
  caracteres, **ou** se for dominado por avisos de cookies/erro ("cookies", "Ocorreu um erro",
  "Access Denied", "captcha", "Robot Check"...).
- Se `data.warning` mencionar shadow DOM, ou o resultado for `insuficiente`: **uma** nova
  tentativa com `X-With-Shadow-Dom: true` e `X-Engine: browser` (gasta tokens: passa pela guarda).
- Se continuar `insuficiente`: gerar o relatório de **falha de extração** (sem chamar a IA), com
  o motivo e a sugestão "abrir manualmente / enviar print".

## 7. Subagente jurídico (IA)

### 7.1 Decisões já tomadas (detalhes em `DECISOES.md`)

- O subagente é **uma chamada direta ao modelo**: prompt de sistema próprio, sem ferramentas.
  **Não** usar subagentes do Claude Code: medimos 5,8x mais caro (`experimentos/2026-12-09-jina-subagente/RESULTADOS.md`).
- Modelo padrão **`claude-haiku-5-5`** (cerca de 20x mais barato que o Sonnet 5.5 nessa tarefa).
  `--modelo sonnet` disponível para comparação.
- Dois backends com a mesma interface (`gerar(system, user, modelo) -> RespostaIA(texto, usage, custo, modelo, backend)`):

| Backend (`LLM_BACKEND`) | Uso | Como |
|---|---|---|
| `claude_cli` (**padrão agora**) | desenvolvimento e testes, pela assinatura | `subprocess`: `claude -p "<instrução>" --system-prompt "<prompt>" --tools "" --model <haiku\|sonnet> --output-format json --no-session-persistence`, com o conteúdo no **stdin** e **`cwd` num diretório temporário fora do projeto** (senão o subagente carrega este CLAUDE.md). Timeout de 600 s. Ler `usage`, `total_cost_usd`, `modelUsage`, `result`. |
| `anthropic_api` | produção (precisa de `ANTHROPIC_API_KEY`) | SDK `anthropic`, `messages.create(model=..., system=..., messages=[...], max_tokens=4000)`. Custo pelo `usage` + `config/pricing.yaml`. |

No backend `claude_cli`, registrar `origin='bot_sdk'` e dois custos: o `total_cost_usd`
informado (com cache de 1h, o que o Claude Code usa) e o estimado sem cache, que é o que a API
cobraria por uma página única (`MEDICAO_DE_CUSTOS.md`, seção 6). No `anthropic_api`, `origin='bot_api'`.

### 7.2 Prompt de sistema — `prompts/subagente_juridico_v1.md`

Criar com este conteúdo (pode ajustar a redação, mas registre a mudança em `DECISOES.md` e
crie uma nova versão de arquivo, `v2`, em vez de editar a `v1`):

```text
Você é um assistente de pesquisa de um escritório de advocacia brasileiro. Recebe o conteúdo de
UMA página web, já convertido para markdown, entre as tags <pagina>. Sua tarefa é extrair as
informações que podem ser úteis para um advogado em casos (consumidor, contratos, LGPD,
responsabilidade civil, direito público, prova de oferta/publicidade etc.).

Regras:
1. Use SOMENTE o que está na página. Nunca complete com conhecimento externo sobre a empresa ou o site.
2. Quando algo não estiver na página, use null ou lista vazia. Não invente CNPJ, endereço, telefone ou datas.
3. O campo "trecho" deve ser cópia LITERAL de um pedaço da página (até 200 caracteres), para o advogado conferir.
4. Pontos de atenção são INDÍCIOS para análise humana, não conclusões. Pode sugerir o fundamento
   legal possível (ex.: "CDC art. 31", "Decreto 7.962/2013", "LGPD art. 7º"), marcado como possível.
5. Se a página não tiver relevância jurídica, diga isso em "relevancia_juridica" e mantenha o resto curto.
6. Escreva em português do Brasil, mesmo que a página esteja em outro idioma.
7. Se o conteúdo parecer incompleto, cortado, bloqueado ou cheio de menus, registre em "limitacoes".
8. Responda APENAS com um objeto JSON válido no formato abaixo, sem texto antes ou depois e sem bloco de código.

Formato:
{
  "titulo": string,
  "tipo_fonte": "orgao_publico" | "legislacao" | "empresa_ecommerce" | "empresa_institucional" |
                "enciclopedia" | "noticia" | "blog_opiniao" | "outro",
  "resumo": string (2 a 4 frases),
  "relevancia_juridica": "alta" | "media" | "baixa" | "nenhuma",
  "responsavel": {
    "nome": string | null, "cnpj": string | null, "endereco": string | null,
    "contatos": [string]
  },
  "informacoes_uteis": [
    {"categoria": "oferta_preco" | "condicoes_venda" | "termos_politicas" | "prazo" |
                  "norma_citada" | "dado_oficial" | "contato" | "outro",
     "descricao": string, "trecho": string}
  ],
  "pontos_de_atencao": [
    {"descricao": string, "fundamento_possivel": string | null, "nivel": "indicio" | "relevante"}
  ],
  "dados_pessoais_expostos": [string],
  "datas_relevantes": [string],
  "limitacoes": [string]
}

Limites: no máximo 10 itens em "informacoes_uteis" e 6 em "pontos_de_atencao".
```

Mensagem do usuário enviada ao modelo:

```text
URL: <url final>
Título informado pelo extrator: <title>
Data da coleta: <ISO 8601>
Conteúdo parcial: <sim, X% do total | não>

<pagina>
<conteúdo>
</pagina>

Extraia as informações conforme as regras e responda só com o JSON.
```

### 7.3 Validação da resposta

- Fazer o parse e validar com Pydantic (`app/ia/schema.py`, espelhando o formato acima).
  Aceitar e remover cercas de código ```json``` se vierem.
- Se o JSON for inválido: **1** nova tentativa, mandando o erro de validação. Se falhar de novo:
  salvar a resposta bruta, marcar o relatório como `erro_formato` e não quebrar o processo.
- **Antialucinação:** para cada `trecho`, normalizar espaços e conferir se aparece no conteúdo.
  Os que não aparecerem recebem `trecho_verificado=false`, e o relatório mostra
  "(trecho não localizado na página)". Contar quantos falharam e gravar nos metadados.

### 7.4 Tamanho da entrada da IA

- Estimar os tokens do Claude como `caracteres / 2.0`. Medido em português: 1,99 a 2,45
  caracteres por token, então 2.0 é uma estimativa conservadora.
- `LLM_MAX_TOKENS_ENTRADA=95000` (padrão): se passar disso, cortar o conteúdo (em fim de
  parágrafo) e marcar o relatório como **parcial**, com a porcentagem analisada. Motivo: acima
  de 100 mil tokens de prompt o Haiku 5.5 cobra 5x mais. Caso real: Wikipedia "Brasil", com cerca
  de 245 mil tokens Claude estimados, seria analisada em cerca de 39%.
- Dividir a página em partes e juntar os resultados (map-reduce) está fora do MVP: registrar
  como próxima etapa.

## 8. Saída

### 8.1 Pasta por execução

```
saidas/
├── indice.csv
└── 2026-12-10/
    └── 153012_books_toscrape_com/
        ├── relatorio.md            # para o advogado
        ├── relatorio.json          # JSON validado (base para o WhatsApp depois)
        ├── conteudo_extraido.md    # o que o Jina devolveu (evidência)
        ├── resposta_bruta_ia.txt   # só se houve erro de formato
        └── metadados.json
```

`metadados.json`: `url`, `url_final`, `titulo`, `coletado_em` (UTC) e `gerado_em`,
`sha256_conteudo`, `status` (`ok | parcial | falha_extracao | erro_formato`),
`extracao` (tokens Jina, do cache ou não, tentativas, opções, aviso do Jina),
`ia` (backend, modelo, versão do prompt, tokens de entrada/saída/cache, custo informado,
custo estimado via API sem cache, % do conteúdo analisado), `trechos_nao_verificados`,
`custo_total_usd` (Jina + IA), `trace_id`.

`indice.csv` (acrescentar uma linha por execução): `gerado_em, url, status, relevancia_juridica,
tokens_jina, jina_do_cache, modelo, tokens_ia_entrada, tokens_ia_saida, custo_total_usd, pasta`.

### 8.2 `relatorio.md`

```markdown
# <título>

**Fonte:** <url_final>
**Coletado em:** <data/hora de Brasília>  |  **Status:** completo / parcial (X% analisado)
**Tipo de fonte:** ...  |  **Relevância jurídica:** ...

## Resumo
...

## Responsável pelo site
- Nome/razão social: ... (ou "não encontrado na página")
- CNPJ: ...
- Endereço: ...
- Contatos: ...

## Informações úteis
1. **[Oferta/preço]** descrição
   > "trecho literal"

## Pontos de atenção (indícios para análise)
- descrição — *fundamento possível: ...*

## Dados pessoais expostos
## Datas relevantes
## Limitações da extração

---
*Relatório gerado automaticamente a partir do conteúdo da página na data da coleta. Não é parecer
jurídico. Confira as informações na fonte. Custo desta análise: US$ X (Jina N tokens; IA M tokens).*
```

## 9. Interfaces

CLI:

```bash
.venv/bin/python -m app analisar <url> [--modelo haiku|sonnet] [--backend claude_cli|anthropic_api] [--sem-cache]
.venv/bin/python -m app lote <arquivo.txt>      # uma URL por linha; para se o orçamento acabar
.venv/bin/python -m app orcamento               # cota Jina: total, consumido, restante
.venv/bin/python -m app custos [--desde AAAA-MM-DD] [--por url|modelo|dia]
```

API (FastAPI, `uvicorn app.api:app`):
- `POST /analisar` `{"url": "...", "modelo": "haiku"}` → JSON com status, relatório (JSON),
  caminho da pasta e custos.
- `GET /orcamento`, `GET /admin/custos`, `GET /health`.
- Sem autenticação por enquanto: escutar só em `127.0.0.1`.

## 10. Medição de custos

Implementar conforme `MEDICAO_DE_CUSTOS.md`: seções 4 (preços em `config/pricing.yaml`),
5.2 (contexto `trace`/`subagent`), 7 (tabelas `llm_calls` e `external_calls` em `data/usage.db`)
e 8 (relatórios). Cada análise é um `trace_id`. A chamada ao Jina e a chamada à IA ficam no
mesmo trace, com `agent_name` = `extrator_jina` e `subagente_juridico`.

Custo do Jina: `units × 0.05 / 1.000.000` USD (configurável em `pricing.yaml`).

## 11. Fases de construção

Ao fim de cada fase: testes passando, `DECISOES.md` atualizado e commit
(`git commit -m "fase N: ..."`). Não avance com teste falhando.

### Fase 0 — Preparação (0 tokens Jina)
- `git init`; conferir se o `.gitignore` cobre `.env`, `.venv/`, `data/`, `saidas/`; primeiro commit.
- Criar `.venv` com `/usr/bin/python3` e instalar `requirements.txt`.
- Conferir se `.env` tem `JINA_API_KEY` **sem imprimir o valor**: `grep -c '^JINA_API_KEY=jina_' .env`.
- **Pronto quando:** `.venv/bin/python -c "import fastapi, anthropic, httpx"` funciona e o repositório tem o primeiro commit.

### Fase 1 — Configuração e custos (0 tokens Jina)
- `config.py`, `config/pricing.yaml`, `usage/` (pricing, context, store, budget).
- Testes: o recálculo do experimento dá exatamente US$ 0,00563035
  (`experimentos/2026-12-09-subagente-claude-code/`); faixa do Haiku (99.999 / 100.001 tokens);
  `inference_geo=us`; guarda de orçamento recusa quando consumido + 170 mil > limite; contexto
  com subagentes em `asyncio.gather`.
- **Pronto quando:** `pytest` passa e `python -m app orcamento` funciona (mesmo que ainda sem semente).

### Fase 2 — Extração (0 tokens Jina)
- `extracao/` (url, jina, cache, qualidade) e `scripts/seed.py`.
- Testes com `respx`: cabeçalhos enviados (`X-Max-Tokens: 170000` etc.); gravação de
  `x-usage-tokens`; cache evita a segunda chamada; guarda bloqueia antes do HTTP; caso do
  Mercado Livre (fixture real) → `insuficiente` → nova tentativa com shadow DOM; URL inválida
  ou localhost recusada.
- Rodar `scripts/seed.py`: `python -m app orcamento` deve mostrar consumido = 228.067.
- **Pronto quando:** testes passam e os 13 sites estão no cache.

### Fase 3 — Subagente (0 tokens Jina; IA pela assinatura)
- `ia/` (schema, backends, subagente), `prompts/subagente_juridico_v1.md`.
- Testes com backend falso: JSON válido, JSON em bloco de código, JSON inválido → nova
  tentativa → `erro_formato`; trecho inexistente → `trecho_verificado=false`; corte em 95 mil
  tokens estimados com porcentagem correta.
- Teste manual com o backend `claude_cli` real em 2 páginas do cache: `example_com` e `books_toscrape_com`.
- **Pronto quando:** testes passam e as 2 chamadas reais devolvem JSON válido.

### Fase 4 — Pipeline, saída e interfaces (0 tokens Jina)
- `pipeline.py`, `saida/`, CLI, API.
- Testes de ponta a ponta com Jina por fixture e IA falsa: pasta criada com os 4 arquivos,
  `indice.csv` com a linha, custos gravados no mesmo `trace_id`; caso de falha de extração não chama a IA.
- **Pronto quando:** `python -m app analisar https://example.com` (do cache) gera a pasta completa.

### Fase 5 — Testes reais (orçamento Jina desta fase: até 100.000 tokens)
1. **Do cache (0 tokens Jina):** `python -m app lote` com os 13 sites de teste
   (`experimentos/2026-12-10-sites-teste/jina_resultados.json`), Haiku, backend `claude_cli`.
   O Mercado Livre vai tentar de novo com shadow DOM, o que gasta poucos tokens: é esperado.
2. **Extrações novas** (URLs pequenas e relevantes para direito):
   - `https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/decreto/d7962.htm` (Decreto do comércio eletrônico)
   - `https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html` (página de produto: oferta/preço)
   - `https://www.python.org/privacy/` (política de privacidade)
3. Comparar Haiku e Sonnet em 3 páginas (`books_toscrape_com`, `gov_br_pt_br`, `amazon_com_br`), do cache.
4. Escrever `experimentos/<data>-e2e/RESULTADOS.md` com: tabela por URL (status, tokens Jina,
   do cache?, tokens IA, custo, relevância, trechos não verificados), problemas encontrados,
   comparação Haiku x Sonnet e consumo total do Jina na fase.
- **Pronto quando:** as 16 URLs têm pasta em `saidas/` (relatório ou falha explicada), nenhuma
  quebrou o processo, e o consumo do Jina na fase está registrado e abaixo de 100 mil.

## 12. Critérios de pronto do MVP

- [x] `pytest` passa sem rede (Jina e IA simulados).
- [x] `python -m app analisar <url>` gera `saidas/<data>/<hora_slug>/` com relatório, JSON, conteúdo e metadados.
- [x] Toda chamada ao Jina e à IA aparece em `data/usage.db` com tokens, custo e `trace_id`.
- [x] `python -m app orcamento` mostra o consumo correto do Jina (semente + chamadas novas).
- [x] É impossível ultrapassar `JINA_LIMITE_TOTAL` (teste cobrindo isso).
- [x] Mercado Livre: falha de extração explicada, sem chamar a IA (ou sucesso com shadow DOM).
- [x] Wikipedia "Brasil": relatório marcado como parcial, com a porcentagem.
- [x] `DECISOES.md` com todas as decisões e o log de consumo do Jina.
- [x] `experimentos/<data>-e2e/RESULTADOS.md` escrito.

(Marcados pelo Claude Code em 2026-12-10, ao fim da Fase 5. Evidências: `pytest`, `saidas/2026-12-10/`,
`experimentos/2026-12-10-e2e/RESULTADOS.md`.)

## 13. Próximas etapas (não fazer agora)

- WhatsApp: converter `relatorio.json` em mensagem curta + PDF/MD anexo; receber link por mensagem.
- Map-reduce para páginas grandes.
- Seguir links internos importantes (termos de uso, política de privacidade, "quem somos").
- Prova técnica: guardar hash e captura (screenshot do Jina, `X-Respond-With: screenshot`) para cadeia de custódia.
- Trocar o backend para `anthropic_api` e medir o custo real (MEDICAO_DE_CUSTOS.md, seção 6, método B).
- (anotado pelo Claude Code na construção, 2026-12-10)
  - Importador de transcripts do Claude Code (`origin=dev_claude_code`), previsto na
    MEDICAO_DE_CUSTOS.md seção 10 (DECISOES.md D-021).
  - Guarda de orçamento entre processos: as reservas em andamento são contadas só dentro do
    processo (D-019). Dois processos chamando o Jina ao mesmo tempo podem passar juntos pela
    guarda. Solução possível: reserva gravada no SQLite (`BEGIN IMMEDIATE`).
  - Desligar o raciocínio (thinking) do Haiku no backend `claude_cli`, se o CLI permitir
    (hoje ~50% dos tokens de saída são de thinking, D-027).
  - Tirar as URLs dos links (`[texto](url)` → `texto`) antes de enviar a página à IA: a
    Wikipedia "Brasil" cai de 493 mil para ~144 mil caracteres (D-038). Muda a entrada da IA.
  - Na nova tentativa com shadow DOM, mandar também `X-No-Cache: true` (D-039).
  - Conversor `relatorio.json` → mensagem de WhatsApp (o envelope `versao_formato: 1` já está pronto, D-033).
