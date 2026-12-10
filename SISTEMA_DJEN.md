# SISTEMA_DJEN.md — Comunicações do DJEN interpretadas por IA (bot-aed)

> Especificação das **Fases 6 a 9** para o Claude Code. Continua o `SISTEMA.md` (Fases 0 a 5,
> já concluídas). Regras permanentes: `CLAUDE.md`. Toda decisão vai para `DECISOES.md` na hora.
> Planejado em 2026-12-10. Fatos sobre a API conferidos em `docs/djen_openapi.yml` e em chamadas
> reais nessa data (amostras em `data/amostras/djen/2026-12-10/`, fora do git).
>
> **Estrutura reorganizada depois da Fase 9 (D-055):** o código está em `app/nucleo/`,
> `app/web/` e `app/djen/`. Os caminhos citados abaixo são os da época da construção; o mapa
> antigo → novo está no D-055 do `DECISOES.md`.

## 1. Objetivo

Consultar a **API pública do DJEN** (Diário de Justiça Eletrônico Nacional, CNJ) por número de
processo, por OAB de advogado ou por nome de parte; organizar as comunicações (intimações,
citações, editais, sentenças publicadas) por processo; e usar a IA (Haiku por padrão, **trocável**)
para gerar um **relatório de situação processual** para o advogado: o que foi publicado, o que
precisa ser feito, audiências marcadas e prazos mencionados, sempre com o trecho literal da
publicação para conferência.

Fora do escopo destas fases: **DataJud** (seção 12), cálculo de data-limite de prazo (feriados por
tribunal), monitoramento agendado, WhatsApp. O Jina **não** é usado aqui: o DJEN já devolve JSON.

## 2. A API do DJEN (o que já sabemos)

`GET https://comunicaapi.pje.jus.br/api/v1/comunicacao` — sem autenticação.

| Parâmetro | Tipo | Observação |
|---|---|---|
| `numeroProcesso` | texto | aceita com ou sem máscara (testado) |
| `numeroOab` + `ufOab` | texto | sempre os dois juntos |
| `nomeAdvogado`, `nomeParte` | texto | busca **parcial**, sem diferenciar maiúsculas nem acentos (testado na Fase 7, D-052) |
| `texto` | texto | busca no conteúdo; não está na lista de parâmetros do OpenAPI, só na descrição, mas **funciona** (testado) |
| `siglaTribunal` | texto | `TJBA`, `TRT5`, `STJ`... (lista em `/comunicacao/tribunal`) |
| `dataDisponibilizacaoInicio` / `Fim` | `AAAA-MM-DD` | |
| `meio` | `D` \| `E` | Diário ou Edital |
| `numeroComunicacao`, `orgaoId` | número | pouco úteis para o advogado |
| `pagina`, `itensPorPagina` | número | `itensPorPagina` só aceita **5 ou 100** |

Regras da própria API (OpenAPI):
- A busca precisa ter pelo menos um de: `siglaTribunal`, `texto`, `nomeParte`, `nomeAdvogado`,
  `numeroOab`, `numeroProcesso` (ou usar 5 itens por página).
- Buscas textuais, por OAB, por processo, com 5 itens por página ou com datas de início e fim
  diferentes param em **10.000 resultados**.
- Fase 7 (D-052): intervalos de 90 dias são aceitos; `numeroProcesso` combina com datas; `texto`
  combina com `numeroOab`; página além do fim devolve 200 com `items` vazio.
- Limite por IP: cabeçalhos `x-ratelimit-limit` (**20**, conferido de novo na Fase 7) e `x-ratelimit-remaining`. Em 429,
  esperar **1 minuto**. Usar vários IPs para contornar é abuso.

Outros endpoints: `GET /comunicacao/{hash}/certidao` (certidão da publicação),
`GET /comunicacao/tribunal` (tribunais por UF, data do último envio),
`GET /caderno/{sigla}/{data}/{meio}` (caderno do dia compactado; não usar nestas fases).

Formato do item (conferido): `id`, `hash`, `data_disponibilizacao` (AAAA-MM-DD),
`siglaTribunal`, `tipoComunicacao` (Intimação, Edital...), `tipoDocumento` (Intimação - Diário,
Despacho, Decisão, Sentença, Edital...), `nomeOrgao`, `nomeClasse`, `codigoClasse`,
`numero_processo` (só dígitos), `numeroprocessocommascara`, `meio`, `link` (documento no sistema
do tribunal), `ativo`, `status`, `motivo_cancelamento`, `data_cancelamento`,
`destinatarios[] {nome, polo}`, `destinatarioadvogados[] {advogado {nome, numero_oab, uf_oab}}`
e **`texto`**.

Observações das amostras reais (TJBA, 09/12/2026):
- O `texto` vem com **tags HTML** (`<b>`, `<u>`, `<big>`) e **entidades** (`&agrave;`).
- Tamanho do `texto`: mediana de ~200 caracteres; máximo de 18.009 na amostra (sentenças).
- Volume: 8.461 comunicações do TJBA num único dia; 1.535 com a palavra "sentença".

## 3. Arquitetura

### 3.1 Princípios

1. **Fontes, tarefas de IA e fluxos separados.** Uma *fonte* traz dados (Jina, DJEN, futuramente
   DataJud). Uma *tarefa de IA* define prompt, formato da resposta e verificação. Um *fluxo* liga
   fonte → tarefa → saída. Fonte nova ou tarefa nova não mexem nas outras.
2. **Modelo trocável por configuração.** Nenhum código de fluxo ou tarefa cita um modelo pelo
   nome. A escolha é feita em `config/modelos.yaml` (por tarefa) e pode ser sobrescrita por
   `--modelo` no CLI ou por variável de ambiente.
3. **Provedor trocável por backend.** O contrato `BackendIA.gerar(...) -> RespostaIA` é o único
   ponto que conhece um provedor. A resposta é JSON em texto, validado com Pydantic. Nada depende
   de recurso exclusivo da Anthropic (tool use, structured outputs), para que outro provedor caiba
   no mesmo contrato.
4. **Um ponto de saída por serviço externo**, como já é com Jina e IA: só `app/fontes/djen/cliente.py`
   chama o DJEN, e toda chamada é registrada em `external_calls`.
5. **Compatibilidade:** os 122 testes atuais continuam passando **sem edição** na Fase 6.
   `app/pipeline.py` e `app/ia/subagente.py` viram fachadas finas que reexportam o código novo.

### 3.2 Visão geral

```
                    ┌──────────── fluxos ─────────────┐
 CLI / API  ──────► │ pagina_web.py      djen.py       │
                    └──────┬───────────────┬──────────┘
                 fontes    │               │      tarefas de IA
          ┌────────────────▼──┐     ┌──────▼─────────────────────────┐
          │ extracao/ (Jina)  │     │ ia/motor.py  executar_tarefa()  │
          │ fontes/djen/      │     │   ├ tarefas/relatorio_pagina.py │
          │ fontes/processo_cnj│    │   └ tarefas/djen_processo.py    │
          └───────┬───────────┘     │ ia/modelos.py (alias→modelo)    │
                  │                 │ ia/backends.py (provedores)     │
                  │                 └──────┬─────────────────────────┘
                  ▼                        ▼
            usage/ (external_calls, llm_calls, trace_id)   saida/ (pastas, render, índice)
```

### 3.3 Organização do repositório (alvo ao fim da Fase 9)

```
bot-aed/
├── CLAUDE.md  SISTEMA.md  SISTEMA_DJEN.md  DECISOES.md  MEDICAO_DE_CUSTOS.md
├── config/
│   ├── pricing.yaml          # só preços (Anthropic, Jina, DJEN = 0)
│   └── modelos.yaml          # NOVO: apelidos, provedor e modelo padrão por tarefa
├── prompts/
│   ├── subagente_juridico_v1.md
│   └── djen_processo_v1.md   # NOVO
├── docs/
│   ├── jina_openapi.json
│   └── djen_openapi.yml      # NOVO (especificação pública do DJEN)
├── app/
│   ├── config.py  dependencias.py  cli.py  cli_analise.py  api.py  __main__.py
│   ├── pipeline.py           # fachada → fluxos/pagina_web.py (compatibilidade)
│   ├── extracao/             # fonte: páginas web via Jina (inalterado)
│   ├── fontes/               # NOVO
│   │   ├── processo_cnj.py   # número CNJ: limpar, formatar, validar DV, tribunal
│   │   └── djen/
│   │       ├── cliente.py    # único lugar que chama o DJEN (HTTP, ritmo, 429, cache, registro)
│   │       ├── consulta.py   # ConsultaDJEN: filtros + validação das combinações
│   │       ├── modelos.py    # Comunicacao, Parte, Advogado (normalizados, Pydantic)
│   │       ├── normalizar.py # HTML→texto, dedupe, ordenação, agrupamento por processo
│   │       └── cache.py
│   ├── ia/
│   │   ├── backends.py       # + parâmetro max_tokens; registro de provedores
│   │   ├── modelos.py        # NOVO: resolve apelido/tarefa → (provedor, modelo, opções)
│   │   ├── motor.py          # NOVO: executar_tarefa() genérico (chamada, 1 retry, verificação)
│   │   ├── verificacao.py    # NOVO: normalização e trecho_existe (saem de subagente.py)
│   │   ├── tarefas/
│   │   │   ├── base.py       # Protocol TarefaIA
│   │   │   ├── relatorio_pagina.py  # lógica atual do subagente jurídico
│   │   │   └── djen_processo.py     # NOVO
│   │   ├── schema.py         # RelatorioIA (inalterado)
│   │   ├── schema_djen.py    # NOVO
│   │   └── subagente.py      # fachada (compatibilidade)
│   ├── fluxos/
│   │   ├── pagina_web.py     # o pipeline atual, movido
│   │   └── djen.py           # NOVO
│   ├── saida/
│   │   ├── gravar.py         # + suporte a subpastas e coluna "fluxo" no índice
│   │   ├── render.py         # relatório de página (inalterado)
│   │   └── render_djen.py    # NOVO
│   └── usage/                # inalterado (+ provider 'djen')
├── scripts/
│   └── reconhecer_djen.py    # NOVO (Fase 7): testes de comportamento da API, ao vivo
├── tests/
│   ├── fixtures/djen/*.example.json   # sintéticos (ver README.md da pasta)
│   └── test_fase6_*.py ... test_fase9_*.py
├── data/      (git ignora) usage.db, cache_jina/, cache_djen/, amostras/
├── saidas/    (git ignora)
└── experimentos/  # só agregados e números, NUNCA nomes de partes/advogados
```

Decisão: **não** mover `app/extracao/` para `app/fontes/web/` agora (só churn de imports e risco
para os testes). Registrar em `DECISOES.md`; pode ser feito depois.

## 4. Modelos trocáveis

### 4.1 `config/modelos.yaml`

```yaml
# Apelido -> provedor e identificador do modelo. Preço de cada modelo fica em pricing.yaml.
modelos:
  haiku:  {provedor: anthropic, modelo: claude-haiku-5-5}
  sonnet: {provedor: anthropic, modelo: claude-sonnet-5-5}
  opus:   {provedor: anthropic, modelo: claude-opus-5-5}

# Modelo e limites por tarefa de IA
tarefas:
  relatorio_pagina:
    modelo: haiku
    max_tokens_saida: 4000
    versao_prompt: subagente_juridico_v1
  djen_processo:
    modelo: haiku
    max_tokens_saida: 3000
    versao_prompt: djen_processo_v1

# Qual backend atende cada provedor. Para 'anthropic', LLM_BACKEND decide:
# claude_cli (assinatura, desenvolvimento) ou anthropic_api (produção).
provedores:
  anthropic: {backends: [claude_cli, anthropic_api]}
```

Ordem de precedência para escolher o modelo de uma tarefa:
`--modelo` do CLI/API > variável `LLM_MODELO_<TAREFA>` (ex.: `LLM_MODELO_DJEN_PROCESSO=sonnet`)
> `LLM_MODELO` (compatibilidade) > `tarefas.<tarefa>.modelo` no YAML.
`--modelo` aceita apelido (`haiku`) ou identificador completo (`claude-haiku-5-5`).

`app/ia/modelos.py` expõe `resolver(tarefa: str, escolha: str | None) -> ModeloResolvido(apelido,
provedor, modelo, backend, max_tokens_saida, versao_prompt)`. Erro claro para apelido
desconhecido, modelo sem preço no `pricing.yaml`, ou provedor sem backend disponível.

Os `aliases` hoje em `pricing.yaml` passam para `modelos.yaml`. Um teste garante que **todo
modelo de `modelos.yaml` tem preço em `pricing.yaml`**.

### 4.2 Contrato do backend

```python
class BackendIA(Protocol):
    nome: str          # 'claude_cli' | 'anthropic_api' | futuro: 'openai_api' ...
    provedor: str      # 'anthropic' | ...
    async def gerar(self, system: str, user: str, modelo: str, max_tokens: int | None = None) -> RespostaIA: ...
```

- `RespostaIA.usage` sempre no formato normalizado (`input_tokens`, `output_tokens`,
  `cache_creation_input_tokens`, `cache_read_input_tokens`, `cache_creation{...}`). Um backend de
  outro provedor converte o formato dele para esse.
- `max_tokens`: o `anthropic_api` passa para a API; o `claude_cli` não tem essa opção no `-p`
  (registrar em `DECISOES.md`; o limite fica só no prompt).
- Para adicionar um provedor no futuro: classe nova em `backends.py`, preços em `pricing.yaml`,
  entrada em `modelos.yaml`. **Não implementar outro provedor agora**; só deixar o registro
  (`criar_backend`) preparado e documentado.

### 4.3 Tarefa de IA genérica

```python
class TarefaIA(Protocol[E, R]):          # E = entrada da tarefa, R = modelo Pydantic da resposta
    nome: str                            # 'relatorio_pagina', 'djen_processo'
    schema: type[R]
    def montar_mensagem(self, entrada: E) -> tuple[str, Preparacao]   # texto do usuário + info de corte
    def verificar(self, resposta: R, entrada: E) -> Verificacao       # antialucinação específica
```

`app/ia/motor.py::executar_tarefa(backend, tarefa, entrada, modelo_resolvido, system)` faz o que
`analisar_conteudo` faz hoje, de forma genérica: chama o backend, extrai e valida o JSON, faz no
máximo **1** nova tentativa com o erro de validação, roda `tarefa.verificar` e devolve
`ResultadoTarefa` (status `ok | erro_formato`, resposta, respostas brutas, tentativas, custos,
verificação, parcial/%).

## 5. Fonte DJEN

### 5.1 `processo_cnj.py`

- `limpar(s) -> str` (só dígitos, exige 20), `formatar(d) -> 'NNNNNNN-DD.AAAA.J.TR.OOOO'`,
  `valido(d) -> bool` (módulo 97: `int(N + AAAA + J + TR + OOOO + DD) % 97 == 1`),
  `gerar_dv(...)` (para fixtures), `tribunal(d) -> str | None`.
- `tribunal`: segmento `J` e `TR` → sigla. Estadual (`J=8`): 01 AC, 02 AL, 03 AP, 04 AM, 05 BA,
  06 CE, 07 DF (`TJDFT`), 08 ES, 09 GO, 10 MA, 11 MT, 12 MS, 13 MG, 14 PA, 15 PB, 16 PR, 17 PE,
  18 PI, 19 RJ, 20 RN, 21 RS, 22 RO, 23 RR, 24 SC, 25 SE, 26 SP, 27 TO → `TJxx`. Trabalho
  (`J=5`): `TRT{TR}`. Federal (`J=4`): `TRF{TR}`. Eleitoral (`J=6`): `TRE-xx`. `J=3`: STJ.
  `J=1`: STF. Demais: `None`. Conferir as siglas contra `tests/fixtures/djen/tribunais.example.json`
  e `data/amostras/djen/2026-12-10/djen_tribunais.json`.
- Testes: os 3 números das fixtures e os números reais de `data/amostras/djen/` (lidos de lá no teste, nunca escritos em arquivo versionado) são válidos;
  trocar um dígito invalida.

### 5.2 Consultas e combinação de filtros — `consulta.py`

`ConsultaDJEN` (Pydantic) com um campo `tipo` e validação por tipo. O cliente só aceita
`ConsultaDJEN` (nunca um dict solto), então combinações inválidas não chegam à API.

| Tipo | Obrigatórios | Opcionais | Padrões | Validações |
|---|---|---|---|---|
| `processo` | `numero_processo` | `desde`, `ate`, `meio` | sem datas = todas as comunicações | número com 20 dígitos e DV válido (se o DV for inválido: erro claro, não consulta) |
| `oab` | `numero_oab`, `uf_oab` | `sigla_tribunal`, `meio`, `desde`, `ate`, `texto` | `desde` = hoje − 7 dias, `ate` = hoje | UF com 2 letras e válida; OAB só dígitos; intervalo ≤ `DJEN_MAX_DIAS_INTERVALO` (30) |
| `parte` | `nome_parte`, `sigla_tribunal`, `desde`, `ate` | `meio` | — | nome com ≥ 2 palavras; intervalo ≤ 30 dias; **aviso de homônimos** no relatório |
| `livre` | pelo menos um filtro-âncora da API (seção 2) | todos | — | só no CLI `djen consultar`, sem IA por padrão (para investigar) |

Regras gerais:
- `desde ≤ ate`; datas no fuso de Brasília; `ate` não pode ser futuro.
- `itensPorPagina` é sempre **100** (nunca 5: o limite de 10 mil e o ritmo valem igual e
  traz 20x menos itens por requisição).
- Combinações úteis documentadas no `--help`:
  - "o que saiu para mim esta semana": `oab` (padrão de 7 dias)
  - "o que saiu no processo X": `processo`
  - "o que saiu no processo X desde a última vez": `processo` + `desde`
  - "editais contra a parte Y no TJBA em novembro": `parte` + `meio=E` + tribunal + intervalo
  - "OAB só no TRT5": `oab` + `sigla_tribunal=TRT5`

### 5.3 Cliente — `cliente.py`

- `httpx.AsyncClient`, timeout 60 s, `User-Agent: bot-aed/<versão> (+contato no .env: DJEN_CONTATO)`.
- **Ritmo:** intervalo mínimo entre requisições `DJEN_INTERVALO_MIN_S=3.2` (≈ 18/min, abaixo dos
  20/min), compartilhado no processo (lock assíncrono). Se `x-ratelimit-remaining ≤ 2`, esperar
  até completar 60 s da janela. Em 429: esperar `DJEN_ESPERA_429_S=60` e tentar **1** vez; se
  falhar de novo, erro `LimiteDJEN` com mensagem clara. Em 5xx/timeout: 1 nova tentativa após 5 s.
- **Paginação:** pedir `pagina=1,2,...` até juntar `count` itens, receber página vazia ou chegar a
  `DJEN_MAX_PAGINAS=10` (1.000 itens). Se `count > ` o que foi trazido, marcar o resultado como
  **truncado** (com `count` e quantos vieram); se `count ≥ 10000`, avisar do teto da API.
- **Cache** (`data/cache_djen/<sha256 da consulta normalizada>.json`, com a data da coleta):
  - consultas cujo `ate` é anterior a hoje: válidas por `DJEN_CACHE_TTL_PASSADO_H=24`;
  - consultas que incluem hoje ou sem datas: `DJEN_CACHE_TTL_HOJE_MIN=30`.
  - `--sem-cache` ignora. Motivo do TTL curto: comunicações podem ser **canceladas** depois.
- **Registro:** cada requisição HTTP vira uma linha em `external_calls`: `provider='djen'`,
  `units=1`. O `target` guarda só o tipo e um hash da consulta (`djen:oab:<sha256[:12]>`), nunca
  a OAB ou o nome da parte, porque são dados pessoais. A consulta completa fica no
  `consulta.json` da pasta de saída (fora do git). Custo 0
  (`pricing.yaml: external.djen: {unit: requisicao, usd_per_million: 0}`). Status `ok`, `erro`,
  `limite`.
- O cliente devolve `ResultadoConsultaDJEN(consulta, itens_brutos, count, paginas, truncado,
  do_cache, coletado_em, avisos)`.

### 5.4 Normalização — `normalizar.py` e `modelos.py`

`Comunicacao` (Pydantic): `id`, `hash`, `data_disponibilizacao` (date), `tribunal`, `orgao`,
`tipo_comunicacao`, `tipo_documento`, `classe`, `numero_processo` (20 dígitos), `numero_formatado`,
`meio`, `link`, `url_certidao` (`https://comunicaapi.pje.jus.br/api/v1/comunicacao/{hash}/certidao`),
`ativa` (bool), `motivo_cancelamento`, `partes[] {nome, polo}`, `advogados[] {nome, oab, uf}`,
`texto` (limpo), `texto_bruto`.

Limpeza do texto: `html.unescape`; `<br>`, `<p>`, `</div>` viram quebra de linha; demais tags
removidas; espaços colapsados mantendo parágrafos. Guardar os dois (`texto` e `texto_bruto`): a
conferência de trechos usa o limpo, e o `fonte.json` guarda o bruto como evidência.

Depois: deduplicar por `id`; ordenar por data (mais antiga → mais nova); agrupar por
`numero_processo` → `ProcessoDJEN(numero, tribunal, orgao, classe, comunicacoes[], partes, advogados)`.
Comunicações **canceladas** continuam no grupo, marcadas (a IA é instruída a desconsiderá-las e o
relatório as lista à parte).

## 6. Tarefa de IA `djen_processo`

Uma chamada de IA **por processo** (não uma para a consulta inteira): o trace, a conferência de
trechos e a falha ficam isolados por processo, e processos grandes não contaminam os pequenos.

### 6.1 Entrada e tamanho

Mensagem do usuário:

```text
Processo: <numero formatado>   Tribunal: <sigla>   Órgão: <orgao>   Classe: <classe>
Consulta feita em: <ISO 8601>   Comunicações enviadas: <n> de <total>   (mais antigas omitidas: sim/não)

<comunicacao id="910001" data="2026-12-01" tipo="Intimação" documento="Intimação - Diário" meio="D" ativa="sim">
Partes: MARIA ... (polo A); LOJA ... (polo P)
Advogados: ... (OAB 99999/BA)
<texto limpo>
</comunicacao>
...

Analise conforme as regras e responda só com o JSON.
```

Limite: `DJEN_MAX_TOKENS_ENTRADA_PROCESSO=60000` estimados (`caracteres / LLM_CARACTERES_POR_TOKEN`).
Se passar, manter as **mais recentes** e omitir as mais antigas, inteiras (nunca cortar uma
comunicação no meio); marcar parcial com quantas ficaram de fora.

### 6.2 Prompt — `prompts/djen_processo_v1.md`

```text
Você é assistente de um escritório de advocacia brasileiro. Recebe as comunicações publicadas no
Diário de Justiça Eletrônico Nacional (DJEN) de UM processo, entre tags <comunicacao>. Sua tarefa é
explicar ao advogado a situação do processo e o que precisa ser feito.

Regras:
1. Use SOMENTE o texto das comunicações. Não invente fatos, valores, nomes, datas ou atos.
2. Comunicações com ativa="não" foram canceladas: não as use para a situação nem para providências;
   cite-as só em "comunicacoes_canceladas".
3. Cada item de "comunicacoes" deve ter o "id" exato da comunicação de origem e um "trecho" que seja
   cópia LITERAL de um pedaço do texto dela (até 250 caracteres).
4. Prazos: preencha "prazo" só se o texto mencionar o prazo (ex.: "no prazo de 15 dias"); copie
   a quantidade e a unidade como estão. Se o texto não disser se são dias úteis ou corridos, use null.
   Se quiser lembrar um prazo legal que o texto não menciona, use "prazo_legal_sugerido", sempre
   marcado como sugestão e com fundamento. NUNCA calcule a data final de um prazo.
5. Audiências, sessões e perícias: copie data, hora e modalidade como aparecem no texto.
6. Classifique o ato: despacho, decisao_interlocutoria, sentenca, acordao, intimacao_generica,
   citacao, edital, audiencia, outro.
7. Pontos de atenção são indícios para análise humana (ex.: "sentença parcialmente procedente:
   avaliar recurso"; "pena de revelia"), não conclusões.
8. Escreva em português do Brasil, de forma objetiva.
9. Responda APENAS com um objeto JSON válido no formato abaixo, sem texto antes ou depois.

Formato:
{
  "processo": {"numero": string, "tribunal": string|null, "orgao": string|null, "classe": string|null},
  "resumo_situacao": string (2 a 5 frases: em que pé está o processo, pelo que foi publicado),
  "ultimo_ato": {"id": number, "data": "AAAA-MM-DD", "descricao": string} | null,
  "comunicacoes": [
    {"id": number, "data": "AAAA-MM-DD", "ato": string, "resumo": string,
     "destinatarios": [string],
     "providencia": string|null,
     "prazo": {"quantidade": number, "unidade": "dias"|"horas"|"meses", "tipo": "uteis"|"corridos"|null} | null,
     "prazo_legal_sugerido": {"descricao": string, "fundamento": string} | null,
     "evento_agendado": {"tipo": string, "data": string, "hora": string|null, "modalidade": string|null} | null,
     "trecho": string}
  ],
  "pontos_de_atencao": [{"descricao": string, "nivel": "indicio"|"relevante"}],
  "comunicacoes_canceladas": [{"id": number, "motivo": string|null}],
  "limitacoes": [string]
}
Limites: no máximo 15 itens em "comunicacoes" (priorize as mais recentes) e 6 em "pontos_de_atencao".
```

### 6.3 Verificação (antialucinação) — `djen_processo.verificar`

Reaproveitar `ia/verificacao.py`. Para cada item de `comunicacoes`:
- `id_verificado`: o `id` existe na entrada (senão o item é marcado e vai para "não verificado").
- `trecho_verificado`: o `trecho` aparece no texto **daquela** comunicação (mesmas regras da
  D-029/D-040).
- `data_verificada`: a `data` do item é a `data_disponibilizacao` daquela comunicação.
- `evento_verificado`: a data do evento aparece no texto da comunicação, em qualquer destes
  formatos: `20/01/2027`, `20.01.2027`, `20 de janeiro de 2027` (com ou sem "de", maiúsculas ou
  não). Mesma ideia para a hora (`09:30`, `9h30`, `09:30 h`).
- `prazo_verificado`: a quantidade aparece no texto perto de "prazo"/"dias"/"horas" (número ou
  por extenso até 30: "cinco", "quinze"...).
- Item que cita comunicação cancelada como ativa: marcar como não verificado.
Gravar o total de falhas por tipo nos metadados. O relatório mostra "(não conferido na
publicação)" ao lado do que falhou.

### 6.4 Custo esperado

Com a mediana de ~200 caracteres por comunicação, um processo típico (2 a 10 comunicações) tem
entrada de ~1.500 a 4.000 tokens com o prompt; com Haiku 5.5 pela API, cerca de **US$ 0,001 por
processo** (estimativa: confirmar na Fase 9). Sentenças longas (18 mil caracteres) chegam a ~12 mil
tokens. Pelo `claude_cli` o custo informado é maior por causa do cache de 1h e do raciocínio.

## 7. Fluxo e saída

### 7.1 `fluxos/djen.py`

```
consulta (ConsultaDJEN)
 └─ trace(feature='djen_<tipo>')
     └─ subagent('fonte_djen'): cliente.buscar(consulta)  -> ResultadoConsultaDJEN
     └─ normalizar -> processos[]
     └─ se 0 itens: relatório "nada publicado no período" (sem IA)
     └─ processos > DJEN_MAX_PROCESSOS_POR_CONSULTA (20): analisar os 20 com comunicação mais recente,
        listar os demais no resumo como "não analisados" (com o motivo)
     └─ para cada processo (sequencial; DJEN_CONCORRENCIA_IA=2 opcional):
          subagent('djen_processo'): executar_tarefa(...)  -> erro de um processo não para os outros
     └─ gravar saída + índice
```

`--sem-ia`: só busca, normaliza e grava `fonte.json` + `resumo.md` sem interpretação (útil para
investigar filtros sem gastar IA).

### 7.2 Pastas

```
saidas/2026-12-10/
├── 101500_djen_processo_1234567-33.2026.8.05.0001/
│   ├── relatorio.md        # situação do processo (para o advogado)
│   ├── relatorio.json      # JSON validado + marcações de verificação
│   ├── fonte.json          # comunicações normalizadas + texto_bruto (evidência)
│   ├── consulta.json       # filtros usados, páginas, count, truncado, do_cache
│   └── metadados.json
└── 101800_djen_oab_BA99999/
    ├── resumo.md           # visão geral: processos, último ato, eventos e prazos mencionados
    ├── consulta.json  metadados.json
    └── processos/
        └── 1234567-33.2026.8.05.0001/  relatorio.md  relatorio.json  fonte.json
```

`saidas/indice.csv`: acrescentar as colunas `fluxo` (`pagina_web` | `djen_processo` | `djen_oab` |
`djen_parte`) e `consulta` (resumo sem dados pessoais, ex.: `oab:BA:***99`, `processo:1234567-33...`)
**no fim** da linha. Se o cabeçalho do arquivo existente for o antigo, renomear para
`indice_ate_AAAA-MM-DD.csv` e começar um novo (registrar em `DECISOES.md`).

### 7.3 `relatorio.md` de um processo

```markdown
# Processo 1234567-33.2026.8.05.0001 — TJBA
**Órgão:** ...  |  **Classe:** ...
**Consulta ao DJEN em:** 10/12/2026 10:15 (Brasília)  |  **Comunicações analisadas:** 3 de 4 (1 cancelada)

## Situação
<resumo_situacao>

## Próximos eventos
| Data | Hora | Evento | Modalidade | Publicação |
| 20/01/2027 | 09:30 | Audiência de conciliação | Telepresencial | 01/12/2026 (id 910001) |

## Providências e prazos mencionados
- **03/12/2026 — Intimação (autora):** juntar comprovante de residência. *Prazo no texto: 5 dias (tipo não informado).*
  > "no prazo de 5 (cinco) dias, juntar aos autos comprovante de residência"

## Linha do tempo
| Data | Ato | Resumo | Destinatários | Documento | Certidão |

## Pontos de atenção (indícios)
## Comunicações canceladas
## Limitações

---
*Gerado automaticamente a partir das publicações do DJEN na data da consulta. Não substitui a
leitura integral das publicações nem o controle de prazos do escritório: as datas-limite NÃO foram
calculadas (dependem de dias úteis e feriados do tribunal). Custo: US$ X (IA M tokens).*
```

`resumo.md` (consultas por OAB/parte): tabela por processo (número, tribunal, último ato e data,
eventos agendados, prazos mencionados, status da análise, link para o relatório). Para `parte`,
aviso fixo: "a busca por nome pode trazer homônimos; confira partes e advogados".

### 7.4 Medição de custos (obrigatória, igual ao fluxo de páginas)

Segue o `MEDICAO_DE_CUSTOS.md`. Nada de novo na forma de medir; o que muda é onde o resultado aparece.

- **Registro:** cada chamada à IA é gravada em `llm_calls` pelo `backends.py` (já é assim), com
  `agent_name='djen_processo'`, `feature='djen_<tipo>'` e o `trace_id` da consulta. Cada
  requisição ao DJEN vai para `external_calls` (`provider='djen'`, custo 0) no mesmo `trace_id`.
  Novas tentativas por erro de formato também são gravadas e somadas.
- **Por processo** (`metadados.json` da pasta do processo): `ia` com backend, modelo, versão do
  prompt, tentativas, tokens de entrada/saída/cache (incluindo raciocínio, se houver), custo
  informado e custo estimado via API sem cache; `djen` com requisições e se veio do cache;
  `custo_total_usd`; `trace_id`; `agent_run_id`.
- **Por consulta** (`metadados.json` da raiz, em OAB/parte): soma de tudo acima, número de
  processos analisados, requisições ao DJEN e **custo médio por processo** (informado e via API).
- **Relatórios:** rodapé do `relatorio.md` com o custo do processo; `resumo.md` com uma coluna de
  custo por processo e o total da consulta.
- **Índice:** uma linha por processo analisado (com `fluxo` e as colunas de tokens/custo já
  existentes) e uma linha de resumo por consulta OAB/parte.
- **CLI:** `python -m app custos --por fluxo` (novo agrupamento, pela `feature`), além dos atuais.
  O agrupamento `--por url` não serve para o DJEN (o `target` é um hash) e deve ignorar essas linhas.
- **Testes (Fase 8):** com backend falso devolvendo `usage` conhecido, conferir que os custos do
  `metadados.json` do processo, da consulta e do `custos --por fluxo` batem com a soma de
  `llm_calls` do `trace_id`, inclusive quando houve nova tentativa.
- **Fase 9:** o `RESULTADOS.md` traz custo por processo (mín., mediana, máx.), custo por consulta,
  Haiku x Sonnet, e a projeção por 1.000 processos via API sem cache.

## 8. Interfaces

CLI (subcomando `djen`):

```bash
.venv/bin/python -m app djen processo <numero> [--desde AAAA-MM-DD] [--ate AAAA-MM-DD] [--modelo haiku] [--sem-ia] [--sem-cache]
.venv/bin/python -m app djen oab <numero> <uf> [--desde] [--ate] [--tribunal TJBA] [--meio D|E] [--max-processos 20] [--modelo]
.venv/bin/python -m app djen parte "<nome completo>" --tribunal TJBA --desde AAAA-MM-DD --ate AAAA-MM-DD [--meio E]
.venv/bin/python -m app djen consultar --filtro chave=valor [--filtro ...] [--com-ia]   # tipo 'livre'
.venv/bin/python -m app djen tribunais                                                  # lista e data do último envio
```

API (mesmas regras de acesso local já existentes): `POST /djen/processo`, `POST /djen/oab`,
`POST /djen/parte` (corpo = campos da `ConsultaDJEN` + `modelo` + `sem_ia`). Resposta com status,
caminho da pasta, lista de processos (número, status, último ato) e custos.

## 9. Configuração nova (`.env.example`)

```
# DJEN
DJEN_BASE_URL=https://comunicaapi.pje.jus.br/api/v1
DJEN_CONTATO=                       # e-mail ou site para o User-Agent (boa prática com API pública)
DJEN_INTERVALO_MIN_S=3.2
DJEN_ESPERA_429_S=60
DJEN_MAX_PAGINAS=10
DJEN_MAX_DIAS_INTERVALO=30
DJEN_MAX_PROCESSOS_POR_CONSULTA=20
DJEN_MAX_TOKENS_ENTRADA_PROCESSO=60000
DJEN_CACHE_TTL_PASSADO_H=24
DJEN_CACHE_TTL_HOJE_MIN=30
# Modelo por tarefa (opcional; padrão em config/modelos.yaml)
# LLM_MODELO_DJEN_PROCESSO=haiku
# LLM_MODELO_RELATORIO_PAGINA=haiku
```

## 10. Privacidade e repositório

- Respostas do DJEN têm nomes de partes, advogados e OABs. O repositório é **público**:
  - respostas reais só em `data/` (cache, amostras) e `saidas/`, ambos fora do git;
  - fixtures de teste **sintéticas** em `tests/fixtures/djen/` (ver o README de lá);
  - `experimentos/<data>-djen/RESULTADOS.md` só com números e agregados, **sem nomes nem
    números de processo reais** (usar "processo A, B, C");
  - `external_calls.target` e logs sem OAB nem nome (hash da consulta);
  - nada de dados pessoais em mensagens de commit, `DECISOES.md` ou testes.
- Antes de cada commit das Fases 7 a 9: `git diff --cached` não pode conter nomes vindos de
  amostras reais. Criar um teste que falhe se algum arquivo versionado contiver um `hash` ou `id`
  de comunicação presente em `data/amostras/djen/` (quando a pasta existir).

## 11. Fases

Ao fim de cada fase: testes passando (os 122 antigos + novos), `DECISOES.md` atualizado e commit
`fase N: ...`. Não avançar com teste falhando.

### Fase 6 — Motor de IA genérico e modelos trocáveis (0 chamadas externas)
- `config/modelos.yaml`, `ia/modelos.py`, `ia/motor.py`, `ia/verificacao.py`,
  `ia/tarefas/base.py`, `ia/tarefas/relatorio_pagina.py`; `BackendIA.gerar(..., max_tokens)`;
  `fluxos/pagina_web.py`; `pipeline.py` e `subagente.py` como fachadas.
- Testes novos: resolução de modelo (precedência da seção 4.1; apelido e id completo; erro para
  apelido desconhecido e para modelo sem preço); todo modelo do YAML tem preço; o motor funciona
  com uma tarefa falsa mínima (prova de que é genérico); o fluxo de página usa o modelo da tarefa.
- **Pronto quando:** os 122 testes antigos passam **sem edição**, mais os novos, e
  `python -m app analisar https://example.com` (do cache) gera a mesma saída de antes.

### Fase 7 — Fonte DJEN (sem IA)
- `fontes/processo_cnj.py`, `fontes/djen/*`, provider `djen` no `pricing.yaml`, CLI
  `djen consultar|processo|oab|parte --sem-ia` e `djen tribunais`.
- Testes com `respx` e as fixtures `.example.json`: validação de todas as combinações da seção
  5.2 (válidas e inválidas); `itensPorPagina=100` sempre; paginação (count 250 → 3 páginas);
  teto de `DJEN_MAX_PAGINAS` → `truncado`; 429 → espera (relógio falso) → 1 nova tentativa →
  `LimiteDJEN`; ritmo mínimo entre chamadas (relógio falso); cache (TTL de hoje x passado);
  normalização (entidades, tags, cancelada, dedupe, agrupamento); `external_calls` sem dado pessoal.
- **Reconhecimento ao vivo** (`scripts/reconhecer_djen.py`, no máximo **15 requisições**, com o
  ritmo da seção 5.3; respostas salvas só em `data/amostras/djen/<data>/`). Responder e registrar
  em `DECISOES.md`:
  1. `nomeParte`: busca exata, parcial, sensível a acento/maiúsculas?
  2. `nomeAdvogado`: idem.
  3. Maior intervalo de datas aceito (testar 30 e 90 dias com `siglaTribunal` + `numeroOab`)?
  4. `numeroProcesso` + intervalo de datas funciona junto?
  5. Combinar `texto` com `numeroOab` funciona?
  6. O que acontece com `pagina` além do fim (vazia? erro?)
  7. Valor atual de `x-ratelimit-limit`.
  Ajustar os padrões da seção 5 conforme o resultado (e registrar).
- **Pronto quando:** testes passam e `python -m app djen processo 1234567-33.2026.8.05.0001 --sem-ia`
  funciona contra o mock, e um processo real funciona ao vivo (escolher um número da amostra em
  `data/amostras/`; **não** escrever esse número em arquivos versionados).

### Fase 8 — Tarefa `djen_processo`, fluxo e saída (IA pela assinatura)
- `prompts/djen_processo_v1.md`, `ia/schema_djen.py`, `ia/tarefas/djen_processo.py`,
  `fluxos/djen.py`, `saida/render_djen.py`, ajustes em `saida/gravar.py`, CLI sem `--sem-ia`, API.
- Testes com backend falso e fixtures: JSON válido; JSON inválido → nova tentativa →
  `erro_formato` sem derrubar os outros processos; cada verificação da seção 6.3 (id inexistente,
  trecho de outra comunicação, data errada, evento com data ausente no texto, prazo inventado,
  comunicação cancelada usada como ativa); corte por tamanho mantendo as mais recentes; consulta
  vazia gera relatório sem IA; OAB com 25 processos analisa 20 e lista 5; pastas e índice; colunas
  novas do índice; mesmo `trace_id` para a fonte e as tarefas.
- Teste manual com `claude_cli` real nas fixtures `comunicacoes_processo.example.json` e
  `comunicacoes_oab.example.json` (dados fictícios: sem problema de privacidade).
- **Pronto quando:** testes passam e as 2 execuções manuais geram relatórios coerentes.

### Fase 9 — Testes reais (DJEN ao vivo; IA pela assinatura)
- Orçamento: no máximo **60 requisições ao DJEN** na fase (é gratuito, mas respeitar o serviço) e
  no máximo **30 processos** analisados pela IA.
- Casos: 3 processos (por número, tirados das amostras), 1 consulta por OAB (pedir ao usuário uma
  OAB que ele possa consultar; **perguntar antes**), 1 consulta por parte com `meio=E`, 1 consulta
  sem resultado. Comparar Haiku e Sonnet em 3 processos.
- `experimentos/<data>-djen/RESULTADOS.md`, **sem dados pessoais**: por caso, comunicações,
  processos, requisições, tokens, custo informado e via API sem cache, falhas de verificação por
  tipo, tempo total; problemas encontrados; comparação de modelos.
- **Pronto quando:** todos os casos geraram pasta (relatório ou explicação), nenhum quebrou o
  processo, e o RESULTADOS.md está escrito sem dados pessoais.

## 12. DataJud (planejado, não construir agora)

Situação em 2026-12-10: a chave pública publicada na wiki do CNJ está **invalidada** (401 "api key
has been invalidated"); o termo de uso restringe a fins **não comerciais** (itens 3.3 e 3.8); a API
**não** traz nomes de partes (só número, classe, assuntos, órgão e movimentos). Quando for
retomado, seguir o mesmo padrão: `app/fontes/datajud/` (cliente único, chave em
`DATAJUD_API_KEY` no `.env`, 401 → mensagem "conferir a chave na wiki"), consulta por
`numeroProcesso` no índice `api_publica_<tribunal>` (o tribunal vem de `processo_cnj.tribunal`),
e uma tarefa de IA que combine movimentos do DataJud com as publicações do DJEN no mesmo relatório.

## 13. Próximas etapas (não fazer agora)

- Cálculo de data-limite de prazos (dias úteis, feriados nacionais/locais, suspensões; regra da
  publicação no DJEN), com calendário por tribunal.
- Monitoramento agendado por OAB (cron) com aviso só do que é novo desde a última consulta.
- Certidão da publicação (`/comunicacao/{hash}/certidao`) baixada e anexada como prova.
- DataJud (seção 12). WhatsApp (resumo curto por processo).
