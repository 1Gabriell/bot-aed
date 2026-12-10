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
- Status: aceita; **confirmada na Fase 5** (Sonnet 13 a 19x mais caro, qualidade equivalente para
  triagem: `experimentos/2026-12-10-e2e/RESULTADOS.md`)
- Decisão: `claude-haiku-5-5` por padrão; Sonnet 5.5 opcional.
- Evidência: o subagente em Haiku custou cerca de 20x menos (US$ 1,54 contra US$ 27,84 por mil
  páginas médias, com o Jina incluído).

### D-010 — Corte da entrada da IA em ~95 mil tokens estimados
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita (o usuário pode mudar `LLM_MAX_TOKENS_ENTRADA`); a estimativa `caracteres / 2.0`
  foi **substituída por D-038** (`caracteres / 1.5`)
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

### D-016 — Experimentos versionados no git, inclusive transcripts com e-mail do usuário
- Data: 2026-12-10 | Fase: 0 | Autor: Claude Code
- Status: substituída pela D-041 (os 2 transcripts com e-mail saíram do git)
- Contexto: os transcripts do Claude Code em `experimentos/` contêm o e-mail institucional do
  usuário (vem do prompt de sistema do Claude Code). Os testes da Fase 1 usam esses arquivos.
- Decisão: comitar tudo no repositório **local** (não há remoto). Nenhuma chave foi encontrada
  nos arquivos (busca por `jina_...` e `sk-ant-` antes do commit). Os arquivos não foram alterados.
- Alternativas consideradas: pôr os transcripts no `.gitignore` (os testes deixariam de funcionar
  num clone novo); apagar o e-mail (proibido alterar `experimentos/`).
- Evidência: commit `fase 0`.

### D-017 — Git iniciado com branch `main`, identidade git já configurada na máquina
- Data: 2026-12-10 | Fase: 0 | Autor: Claude Code
- Status: aceita
- Decisão: `git init -b main`; usar a identidade global já configurada. `docs/jina_openapi.json`
  também é versionado (não tem segredo).

### D-018 — Custos calculados com `Decimal`; apelidos e sufixo de data aceitos
- Data: 2026-12-10 | Fase: 1 | Autor: Claude Code
- Status: aceita
- Decisão: `app/usage/pricing.py` lê `config/pricing.yaml` convertendo os preços para `Decimal`,
  o que faz o recálculo do experimento dar exatamente `0.00563035`. Modelos aceitam apelido
  (`haiku`, `sonnet`, `opus`, em `aliases` no YAML) e nome com sufixo de data
  (`claude-haiku-5-5-2026...`, resolvido pelo prefixo mais longo). Modelo fora da tabela gera
  `ModeloDesconhecido`. Sem o detalhamento `cache_creation.ephemeral_*`, todo o cache gravado é
  tratado como de 5 min (TTL padrão da API).
- Alternativas consideradas: `float` (o recálculo bate só com tolerância).
- Evidência: `tests/test_fase1_custos.py::test_recalculo_experimento_bate_exatamente`.

### D-019 — Guarda de orçamento conta reservas em andamento
- Data: 2026-12-10 | Fase: 1 | Autor: Claude Code
- Status: aceita
- Contexto: a API pode processar URLs em paralelo; duas chamadas simultâneas poderiam passar
  pela guarda antes de qualquer uma gravar o consumo.
- Decisão: `GuardaOrcamentoJina.reservar()` soma 170 mil por chamada em andamento (com lock) à
  conta das duas regras da seção 5. "Execução" = o processo (uma guarda por processo).
  O consumo total vem sempre do SQLite, somando todos os ambientes.
- Evidência: `test_guarda_conta_reservas_em_andamento`, `test_impossivel_ultrapassar_limite_total_em_sequencia`.

### D-020 — Tabela extra `analises` em `data/usage.db`
- Data: 2026-12-10 | Fase: 1 | Autor: Claude Code
- Status: aceita (desvio pequeno da MEDICAO_DE_CUSTOS.md, seção 7)
- Contexto: `python -m app custos --por url` precisa ligar o custo da IA à URL, mas `llm_calls`
  não tem URL e, quando a página vem do cache, não há linha em `external_calls`.
- Decisão: tabela `analises (trace_id, ts, environment, url, status, modelo, pasta)`, uma linha
  por análise. As tabelas `llm_calls` e `external_calls` seguem o schema da seção 7 sem mudanças.

### D-021 — Escopo da medição: sem importador de transcripts nem `usage/client.py`
- Data: 2026-12-10 | Fase: 1 | Autor: Claude Code
- Status: aceita
- Contexto: a MEDICAO_DE_CUSTOS.md, seção 10, lista `import_claude_code.py` e `usage/client.py`;
  a SISTEMA.md (seções 4 e 10) pede só as seções 4, 5.2, 7 e 8, e o CLAUDE.md define
  `app/ia/backends.py` como o único lugar que chama a IA.
- Decisão: o wrapper da IA é `app/ia/backends.py` (faz o papel do `client.py`). O importador de
  transcripts do Claude Code (`origin=dev_claude_code`) fica em "Próximas etapas".
- Testes de arquitetura garantem que só `backends.py` usa o SDK `anthropic` e só `jina.py` chama o Jina.

### D-022 — Testes bloqueiam qualquer conexão TCP
- Data: 2026-12-10 | Fase: 1 | Autor: Claude Code
- Status: aceita
- Decisão: `tests/conftest.py` tem uma fixture automática que faz `socket.connect` falhar para
  IPv4/IPv6. Se algum teste tentar usar a rede (Jina ou IA de verdade), ele quebra na hora.
  As `Settings` dos testes não leem o `.env` e usam uma chave falsa.

### D-023 — Chave do cache por variante; entradas da semente não expiram
- Data: 2026-12-10 | Fase: 2 | Autor: Claude Code
- Status: aceita (complementa D-015)
- Contexto: a SISTEMA.md (6.2) pede "opções diferentes = chave diferente", mas também que as
  entradas da semente (coletadas sem `X-Max-Tokens`/`X-Retain-Images`) valham para as opções
  atuais. Além disso, com TTL de 30 dias, a semente expiraria em 2027-01-09 e uma análise desses
  sites voltaria a gastar tokens (proibido extrair de novo os 13 sites).
- Decisão: a chave é `sha256(URL normalizada)` para a variante **padrão** e
  `sha256(URL normalizada + "#variante=shadow_dom_browser")` para a nova tentativa. Mudar
  `X-Max-Tokens` ou `X-Retain-Images` **não** invalida o cache (as opções usadas ficam gravadas
  na entrada, para auditoria). Entradas da semente têm `origem="seed"` e `fixo=true`: não
  expiram. Entradas novas expiram em `CACHE_JINA_TTL_DIAS`. A data de coleta das entradas da
  semente é o horário de modificação do arquivo `raw/*.json` (2026-12-10, UTC).
- Alternativas consideradas: incluir todas as opções na chave (a semente nunca seria usada).

### D-024 — Validação de URL sem resolver DNS
- Data: 2026-12-10 | Fase: 2 | Autor: Claude Code
- Status: aceita
- Decisão: `app/extracao/url.py` recusa esquema diferente de http/https, URL > 2048 caracteres,
  espaços, usuário/senha na URL, `localhost` e sufixos internos (`.local`, `.localhost`,
  `.internal`, `.lan`, `.home.arpa`), IP não global (privado, loopback, link-local, reservado,
  0.0.0.0), hosts numéricos (`http://2130706433/`, `0x7f000001`) e nomes sem ponto. Não resolve
  DNS: quem busca a página é o Jina, fora da nossa rede, então o risco de SSRF contra a máquina
  local é baixo, e resolver DNS exigiria rede nos testes.
- Normalização (base do cache): esquema e domínio em minúsculas, sem porta padrão, sem
  fragmento (`#...`), caminho vazio vira `/`. Query string mantida.

### D-025 — Regra de qualidade calibrada nos 13 sites: 200 caracteres de texto visível
- Data: 2026-12-10 | Fase: 2 | Autor: Claude Code
- Status: **pendente de confirmação** (desvio da SISTEMA.md 6.3, que sugere 400)
- Contexto: com 400 caracteres "sem links e espaços", as duas páginas do webscraper.io (que a
  SISTEMA.md classifica como ok, com produtos e preços) seriam `insuficiente`: têm 274 e 301
  caracteres removendo os links inteiros, ou 345 e 380 mantendo o texto dos links. Elas
  disparariam uma nova extração (gasto de tokens) e um relatório de falha indevido.
- Decisão: "texto visível" = conteúdo sem imagens, com links trocados pelo texto âncora, sem
  URLs soltas e sem espaços. Mínimo: **200** caracteres (`MIN_CARACTERES_UTEIS` em
  `qualidade.py`). Continua `insuficiente` se `tokens < 150` ou se os parágrafos com termos de
  cookies/erro/bloqueio (`TERMOS_AVISO`) somarem **50% ou mais** do texto visível.
  Resultado nos 13 sites: 12 ok e só o Mercado Livre `insuficiente` (72 tokens, 178 caracteres,
  dominado por cookies/erro), como a tabela da SISTEMA.md espera.
- Evidência: `tests/test_fase2_extracao.py::test_qualidade_ok_nas_fixtures_boas` (parametrizado
  com os 12 sites) e `test_qualidade_mercado_livre_insuficiente`.

### D-026 — Política de novas tentativas do Jina
- Data: 2026-12-10 | Fase: 2 | Autor: Claude Code
- Status: aceita
- Decisão:
  - HTTP 429/5xx: 1 nova tentativa após `JINA_ESPERA_RETRY_S` (5 s), passando de novo pela
    guarda. Cada tentativa vira uma linha em `external_calls` (`erro_cobrado` se veio
    `x-usage-tokens` > 0, senão `erro`).
  - Timeout/erro de rede e 4xx: **sem** nova tentativa (o Jina pode ter cobrado; não arriscar
    gastar duas vezes). Grava `erro` com 0 tokens, porque não há como saber o consumo.
  - Qualidade: a nova tentativa com shadow DOM + browser acontece se a primeira for
    `insuficiente` **ou** se o Jina avisar sobre shadow DOM (mesmo com qualidade ok). Se a
    segunda for melhor, ela é usada; se a primeira era ok e a segunda não ajudou (ou foi barrada
    pela guarda), usa-se a primeira; se as duas forem insuficientes, relatório de falha.
  - `OrcamentoJinaEsgotado` na extração vira falha de extração explicada (o processo não quebra).
  - Página servida do cache funciona mesmo com o orçamento esgotado (não gasta tokens).
- Sem `JINA_API_KEY` no `.env`, nenhuma chamada é feita (não usamos o modo sem chave do Jina).

### D-027 — Detalhes do backend `claude_cli`
- Data: 2026-12-10 | Fase: 3 | Autor: Claude Code
- Status: aceita
- Decisão: o conteúdo (cabeçalho + `<pagina>...</pagina>`) vai pelo **stdin** e a última linha
  da mensagem ("Extraia as informações...") vai como argumento de `-p`, como no experimento de
  2026-12-09. `cwd` = `tempfile.TemporaryDirectory()` (fora do projeto). `ANTHROPIC_API_KEY` é
  removida do ambiente do subprocesso, para garantir o uso da assinatura. O modelo é passado
  pelo nome completo (`claude-haiku-5-5`). `--bare` não serve: exige API key (não aceita OAuth).
  `cost_usd` = `total_cost_usd` informado; `cost_bot_estimated_usd` = custo via API sem cache;
  `session_id` e a versão do Claude Code são gravados. `message_id` fica nulo (o CLI não informa).
- Observação (medida no teste manual): pelo CLI, o Haiku 5.5 usa **raciocínio (thinking)**:
  583 e 798 tokens de thinking nas duas páginas, que entram como saída (~50% da saída). O
  backend `anthropic_api` não liga o thinking, então a saída deve ser menor em produção.
- Evidência: `data/teste_subagente/*.json` (não versionado); `tests/test_fase3_subagente.py`.

### D-028 — Validação tolerante do JSON da IA
- Data: 2026-12-10 | Fase: 3 | Autor: Claude Code
- Status: aceita
- Contexto: pequenas variações (ex.: "Média" em vez de "media") gastariam uma nova chamada à IA
  sem necessidade.
- Decisão: em `app/ia/schema.py`, os valores de enum são normalizados (minúsculas, sem acento,
  espaço/hífen/barra viram `_`). `categoria` e `tipo_fonte` desconhecidos viram `"outro"`;
  `relevancia_juridica` desconhecida continua sendo erro. `null` em listas vira lista vazia.
  Itens além do limite (10 informações, 6 pontos) são cortados, com uma nota em `limitacoes`.
  Campos extras são ignorados. Cercas ```` ```json ```` e texto em volta do JSON são removidos.
- Nova tentativa (no máximo 1): reenvia a mesma mensagem (com a página) mais a resposta anterior
  (até 4.000 caracteres) e o erro de validação. Se falhar de novo: `erro_formato`, com as duas
  respostas brutas salvas.

### D-029 — Conferência dos trechos (antialucinação)
- Data: 2026-12-10 | Fase: 3 | Autor: Claude Code
- Status: aceita
- Decisão: os dois lados passam pela mesma normalização: Unicode NFC, aspas/travessões
  tipográficos uniformizados, imagens removidas, links `[texto](url)` trocados pelo texto,
  marcas markdown (`* _ \` # > |`) removidas, espaços colapsados e sem diferença de
  maiúsculas/minúsculas. Trechos com reticências (`...`, `…`, `[...]`) são conferidos por
  partes, na ordem. A conferência é feita contra a parte **analisada** do conteúdo (não contra a
  página inteira, no caso de corte).
- Alternativas consideradas: comparação exata (falharia em trechos com markdown, como o
  `**Warning!**` do books.toscrape) ou fuzzy matching (deixaria passar trechos inventados).

### D-030 — Prompt v1 e mensagem do usuário
- Data: 2026-12-10 | Fase: 3 | Autor: Claude Code
- Status: aceita
- Decisão: `prompts/subagente_juridico_v1.md` é cópia literal do bloco da SISTEMA.md 7.2 (um
  teste garante isso). O modelo da mensagem do usuário está em `app/ia/subagente.py`
  (`montar_mensagem`). A porcentagem de "Conteúdo parcial" é medida em caracteres.
- Corte da entrada (D-010): `caracteres / 2.0` tokens; limite de 95.000 vira 190.000
  caracteres, cortados no último `\n\n` antes do limite (ou `\n`, ou corte seco se não houver
  quebra na segunda metade). Wikipedia "Brasil": 38,5% analisado.

### D-031 — Nome das pastas de saída no horário de Brasília
- Data: 2026-12-10 | Fase: 4 | Autor: Claude Code
- Status: aceita
- Contexto: a convenção é gravar datas em UTC e exibir no horário de Brasília. O nome da pasta
  é para o advogado navegar: em UTC, uma análise feita às 22h de Brasília cairia na pasta do dia
  seguinte.
- Decisão: `saidas/AAAA-MM-DD/HHMMSS_<slug>/` usa data/hora de **Brasília**. Dentro dos
  arquivos (`metadados.json`, `indice.csv`) as datas continuam em UTC (ISO 8601 com `Z`). Se a
  pasta já existir (mesma URL no mesmo segundo), ganha o sufixo `_2`, `_3`...

### D-032 — Status extra `erro_ia`
- Data: 2026-12-10 | Fase: 4 | Autor: Claude Code
- Status: aceita (acréscimo à SISTEMA.md 8.1)
- Contexto: a seção 8.1 prevê `ok | parcial | falha_extracao | erro_formato`, mas a chamada à
  IA pode falhar sem resposta (CLI fora do ar, timeout, sem `ANTHROPIC_API_KEY`).
- Decisão: status `erro_ia`, com relatório explicando o erro e os 4 arquivos gravados
  (o conteúdo extraído fica como evidência). O processo não quebra; o lote continua.

### D-033 — Formato do `relatorio.json` e do `conteudo_extraido.md`
- Data: 2026-12-10 | Fase: 4 | Autor: Claude Code
- Status: aceita
- Decisão: `relatorio.json` = `{versao_formato: 1, status, url, url_final, coletado_em, parcial,
  pct_analisado, relatorio: <JSON validado da IA com trecho_verificado> | null, falha: {...} | null}`.
  O envelope deixa o arquivo autossuficiente para o futuro conversor de WhatsApp.
  `conteudo_extraido.md` é o conteúdo **completo e sem alteração** devolvido pelo Jina (mesmo
  quando a IA analisou só uma parte), e `sha256_conteudo` é o hash desse arquivo.
- `metadados.json` tem os campos da seção 8.1, mais `custo_jina_usd`, `custo_ia_usd`,
  `caracteres_conteudo`, `pasta`, `ambiente` e o detalhe das tentativas de extração.
  `ia.tokens_entrada_estimados` é a estimativa (caracteres/2) só da mensagem do usuário.

### D-034 — API só para clientes locais e nomes dos endpoints
- Data: 2026-12-10 | Fase: 4 | Autor: Claude Code
- Status: aceita
- Decisão: além de subir o uvicorn em `127.0.0.1`, um middleware responde 403 a qualquer
  cliente que não seja local (defesa extra se alguém usar `--host 0.0.0.0`). Endpoints como na
  SISTEMA.md 9: `POST /analisar`, `GET /orcamento`, `GET /admin/custos?por=&desde=`,
  `GET /health` (a MEDICAO_DE_CUSTOS.md fala em `/admin/costs`; vale o nome da SISTEMA.md).
  URL recusada ou modelo desconhecido: HTTP 422.

### D-035 — Comportamento do `lote`
- Data: 2026-12-10 | Fase: 4 | Autor: Claude Code
- Status: aceita
- Decisão: linhas vazias e começadas com `#` são ignoradas. URL recusada ou erro inesperado em
  uma URL: registra e segue para a próxima. Se a guarda do Jina recusar uma chamada
  (orçamento total ou por execução), a URL ganha a pasta de falha explicada e o lote **para**.
  Lembrete: como a guarda reserva 170 mil por chamada e o máximo por execução é 200 mil, num
  mesmo processo só cabem extrações novas enquanto o gasto da execução for ≤ 30 mil tokens.
  URLs servidas do cache não gastam nada e não são afetadas.

### D-036 — Fase 5: teto por chamada para garantir o orçamento de 100 mil tokens da fase
- Data: 2026-12-10 | Fase: 5 | Autor: Claude Code
- Status: aceita (vale só para os testes da Fase 5; o padrão de 170 mil por página não muda)
- Contexto: a guarda reserva 170 mil por chamada, mas o orçamento da fase inteira é de 100 mil.
  A nova tentativa do Mercado Livre com `X-Engine: browser` pode trazer a página toda.
- Decisão: cada processo da Fase 5 que pode chamar o Jina roda com variáveis de ambiente
  (sem mexer no `.env`) `JINA_MAX_TOKENS_POR_PAGINA=N` e `JINA_MAX_TOKENS_POR_EXECUCAO=N`.
  Com isso, cada processo faz **no máximo uma** chamada cobrada de até N tokens. Tetos:
  Mercado Livre (shadow DOM) 30.000; Decreto 7.962 30.000; página de produto 10.000; política
  de privacidade do python.org 25.000. Pior caso: 95.000 < 100.000.
- Risco conhecido: se o Jina cobrar a página inteira mesmo cortando no `X-Max-Tokens` (P-2), o
  teto não limita a cobrança. O consumo real (`x-usage-tokens`) vai para o log abaixo.

### D-037 — Sinalizar página cortada pelo `X-Max-Tokens` do Jina
- Data: 2026-12-10 | Fase: 5 | Autor: Claude Code
- Status: aceita
- Contexto: quando o Jina corta a página no `X-Max-Tokens`, o sistema não tinha como avisar
  (o corte da seção 7.4 é outro: o da entrada da IA).
- Decisão: se os tokens devolvidos chegarem a 99% ou mais do `X-Max-Tokens` usado naquela
  coleta, `metadados.extracao.cortado_no_limite_jina` recebe o limite e o relatório ganha uma
  linha em "Limitações". O status não muda (continua `ok`), porque não sabemos quanto faltou.

### D-038 — Estimativa de tokens da IA: 1,5 caracteres por token (era 2,0)
- Data: 2026-12-10 | Fase: 5 | Autor: Claude Code
- Status: **pendente de confirmação** (substitui a estimativa da D-010; o limite de 95 mil continua)
- Contexto: no lote da Fase 5, a Wikipedia "Brasil" cortada em 190.000 caracteres
  (95 mil × 2,0) deu **103.110 tokens reais** de prompt no Haiku: passou da faixa de 100 mil e
  custou 5x mais (US$ 0,107 informado; US$ 0,056 via API sem cache). A medida dos 12 relatórios
  (descontando ~1.600 tokens fixos de prompt e cabeçalho) deu de **1,47 a 2,49** caracteres por
  token: páginas com muitos links e URLs ficam abaixo de 2,0 (Amazon 1,52; webscraper 1,47;
  Wikipedia 1,87; IBGE 1,91). Os 1,99 a 2,45 da D-010 foram medidos em texto corrido de lei.
- Decisão: `LLM_CARACTERES_POR_TOKEN=1.5` (novo campo de configuração, padrão 1,5). O limite de
  95 mil tokens estimados vira 142.500 caracteres. Wikipedia "Brasil": cerca de 29% analisado
  (antes 38,5%). Páginas de até ~142 mil caracteres continuam inteiras.
- Alternativas consideradas: baixar `LLM_MAX_TOKENS_ENTRADA` (mesmo efeito, mas a estimativa
  continuaria errada); contar os tokens antes de enviar (`count_tokens` exige API key, ainda não
  há); tirar as URLs dos links antes de enviar à IA (reduziria muito os tokens da Wikipedia,
  mas muda a entrada da IA: registrado como próxima etapa).
- Evidência: `experimentos/2026-12-10-e2e/lote_13_sites.log` e `saidas/2026-12-10/*/metadados.json`.

### D-039 — Mercado Livre: falha confirmada com shadow DOM + browser
- Data: 2026-12-10 | Fase: 5 | Autor: Claude Code
- Status: aceita
- Contexto: a nova tentativa com `X-With-Shadow-Dom: true` + `X-Engine: browser` custou 72
  tokens e devolveu o mesmo aviso de cookies/erro. O Jina avisou "This is a cached snapshot of
  the original page, consider retry with caching opt-out", e a `finalUrl` da coleta original já
  era `/gz/account-verification` (verificação antirrobô do site).
- Decisão: manter o relatório de falha (sem IA), como previsto. **Não** repetir a extração
  com `X-No-Cache` (seria uma terceira extração de um dos 13 sites de teste). Registrado como
  próxima etapa: incluir `X-No-Cache: true` na nova tentativa, já que o objetivo dela é uma
  renderização nova.

### D-040 — Conferência de trechos aceita também a cópia literal
- Data: 2026-12-10 | Fase: 5 | Autor: Claude Code
- Status: aceita (complementa D-029)
- Contexto: na comparação Haiku x Sonnet (Amazon), o Sonnet citou um trecho literal com um link
  markdown cortado ao meio (`Condições de Uso](https://...)`). A normalização da D-029 troca
  `[texto](url)` por `texto` só quando o link está inteiro, então a cópia literal deixou de bater.
- Decisão: o trecho é verificado se aparecer na forma **sem markdown** (D-029) **ou** na forma
  **literal** (só NFC, aspas/travessões e espaços normalizados, sem diferença de caixa), que é o
  critério original da SISTEMA.md 7.3, **ou** na forma literal ignorando todos os espaços (o texto
  do Decreto 7.962 no Planalto tem palavras quebradas pelo próprio site: "I  I -", "ante  riores").
  Rechecagem dos relatórios da Fase 5: trechos não verificados caíram de 13 para 9; os 9 que
  sobraram são reformatações reais da IA (link virou "texto (url)", itens de lista unidos por
  ";", linha de tabela reescrita, frase resumida) e devem mesmo ser conferidos pelo advogado.
- Evidência: o outro trecho marcado no mesmo relatório era um erro real do Sonnet ("De:R$4.799,90
  **R$4.799,90**" na página virou "De:R$4.799,90 **R$3.999,90**"), e continua sendo marcado.
  `tests/test_fase3_subagente.py::test_trecho_literal_com_link_markdown_cortado`.

### D-041 — Projeto renomeado para bot-aed e publicado no GitHub
- Data: 2026-12-10 | Fase: pós-MVP | Autor: Claude Code, a pedido do usuário
- Status: aceita (pedido do usuário; respostas dele sobre P-5 e visibilidade)
- Pedido: renomear a pasta, criar o repositório `bot-aed` e fazer os commits sem a linha
  `Co-Authored-By` do Claude.
- Feito:
  - Pasta `/home/gabri/projetos/bot_direito` → `/home/gabri/projetos/bot-aed`. Os caminhos
    absolutos da `.venv` (shebangs e `activate`) foram corrigidos com `sed`; o nome do projeto
    mudou nos títulos de `CLAUDE.md`, `SISTEMA.md`, `MEDICAO_DE_CUSTOS.md`, na API e no prefixo
    da pasta temporária da IA. `experimentos/` não mudou (os caminhos antigos lá são histórico).
  - Histórico reescrito (o repositório ainda não tinha remoto): as mensagens dos 6 commits de
    fase perderam a linha `Co-Authored-By`; o conteúdo dos commits não mudou. Os hashes antigos
    citados no resumo da sessão (32f906e … 16614f9) não valem mais.
  - P-5, escolha do usuário: os 2 transcripts que contêm o e-mail
    (`2026-12-09-subagente-claude-code/transcripts/main.jsonl` e
    `2026-12-09-jina-subagente/runs/claude_code_subagente_transcripts/ac57bd5b-….jsonl`) saíram de
    todo o histórico e entraram no `.gitignore`. Continuam no disco, idênticos (sha256
    conferido). Como os testes da Fase 1 liam `main.jsonl`, os registros `assistant` (id, modelo,
    usage) foram copiados para `tests/fixtures/usages_experimento_subagente.json`, e um teste
    confere a fixture contra os transcripts quando eles existem.
  - Repositório público `bot-aed` no GitHub (visibilidade escolhida pelo usuário). Antes do
    envio: nenhuma chave no histórico (busca por `jina_`, `sk-ant-`, `ghp_`); os "tokens" nos
    JSON do Jina são CSRF públicos das próprias páginas (Amazon, Mercado Livre).
- Atenção: o e-mail do autor dos commits (`git config user.email`) aparece publicamente no
  GitHub; ele não foi alterado.

### D-042 — Integração com o DJEN planejada em `SISTEMA_DJEN.md` (Fases 6 a 9)
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Contexto: o usuário quer consultar a API pública do DJEN e interpretar as comunicações com IA.
- Decisão: especificação separada em `SISTEMA_DJEN.md`: Fase 6 (motor de IA genérico e modelos
  trocáveis), 7 (fonte DJEN sem IA), 8 (tarefa `djen_processo`, fluxo e saída), 9 (testes reais).
  O Jina não é usado nesse fluxo (o DJEN já devolve JSON).
- Evidência: `docs/djen_openapi.yml` (especificação oficial, baixada em 2026-12-10) e chamadas
  reais nessa data (amostras em `data/amostras/djen/2026-12-10/`, fora do git).

### D-043 — Modelo de IA escolhido por tarefa em `config/modelos.yaml`
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário + Hermes
- Status: aceita
- Contexto: o usuário quer poder trocar de modelo (e de provedor) no futuro.
- Decisão: apelidos, provedor e modelo padrão por tarefa em `config/modelos.yaml`; precedência
  `--modelo` > `LLM_MODELO_<TAREFA>` > `LLM_MODELO` > YAML. Resposta sempre como JSON em texto
  validado por Pydantic, sem recursos exclusivos de um provedor. Outros provedores: só o ponto de
  extensão em `backends.py`, sem implementação agora.
- Alternativas consideradas: usar tool use / structured outputs da Anthropic (descartado: prende o
  sistema a um provedor).

### D-044 — Motor de tarefas de IA genérico; fachadas para compatibilidade
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Decisão: `ia/motor.py::executar_tarefa` + `ia/tarefas/*` (cada tarefa define prompt, schema e
  verificação). `pipeline.py` e `ia/subagente.py` viram fachadas. Os 122 testes atuais passam sem
  edição. `app/extracao/` não é movido para `app/fontes/` (evita churn); pode ser feito depois.

### D-045 — Dados reais do DJEN/DataJud fora do git; fixtures sintéticas
- Data: 2026-12-10 | Fase: planejamento | Autor: usuário
- Status: aceita
- Contexto: as respostas trazem nomes de partes, advogados e OABs; o repositório é público.
- Decisão: amostras reais só em `data/amostras/` (ignorado); fixtures de teste sintéticas em
  `tests/fixtures/djen/*.example.json` (nomes fictícios, números CNJ com DV válido); `.gitignore`
  com rede de segurança (`**/amostras_reais/`, `**/*.real.json`, `experimentos/**/djen_*.json`,
  `experimentos/**/datajud_*.json`). `external_calls.target` guarda só um hash da consulta.
  As amostras de 2026-12-10 saíram de `experimentos/` para `data/amostras/djen/2026-12-10/`.

### D-046 — Uma chamada de IA por processo; prazos sem data-limite
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita
- Decisão: consultas por OAB/parte são agrupadas por processo e cada processo é uma tarefa de IA
  (máx. 20 por consulta). A IA copia prazos mencionados no texto, mas **nunca** calcula a
  data-limite (depende de dias úteis e feriados do tribunal); o relatório avisa isso.
  Datas de eventos, prazos, ids e trechos são conferidos contra a comunicação de origem.

### D-047 — DataJud adiado
- Data: 2026-12-10 | Fase: planejamento | Autor: Hermes
- Status: aceita (rever quando o CNJ publicar chave nova)
- Contexto: em 2026-12-10 a chave pública da wiki do CNJ devolve 401 "api key has been
  invalidated"; o termo de uso restringe a fins não comerciais (itens 3.3 e 3.8); a API não traz
  nomes de partes.
- Decisão: não construir agora; desenho reservado em `SISTEMA_DJEN.md`, seção 12.

### D-048 — Fase 6: como manter os 122 testes antigos sem edição
- Data: 2026-12-10 | Fase: 6 | Autor: Claude Code
- Status: aceita
- Contexto: os testes antigos usam um backend falso com `gerar(system, user, modelo)` (sem
  `max_tokens`), um backend quebrado com `gerar(self, *a)`, trocam `app.pipeline.criar_backend`
  com `monkeypatch` e conferem `TabelaPrecos.resolver_modelo("haiku")`.
- Decisão:
  1. O motor passa `max_tokens` ao backend **só se** o `gerar` dele aceitar esse parâmetro
     (inspeção da assinatura). Backends reais aceitam; fakes antigos continuam funcionando.
  2. `app/pipeline.py` mantém uma função `analisar_url` fina que chama `fluxos/pagina_web.py`
     passando o `criar_backend` lido do próprio módulo `pipeline` na hora da chamada (assim o
     `monkeypatch` dos testes continua valendo). Os demais nomes são reexportados.
  3. Os apelidos saem do `pricing.yaml` e passam a viver só no `modelos.yaml`; o
     `carregar_tabela` lê os apelidos do `modelos.yaml` da mesma pasta (se o `pricing.yaml` não
     tiver `aliases`). Assim `resolver_modelo("haiku")` continua funcionando nos backends.
  4. `LLM_MODELO` passa a ter padrão vazio (antes `claude-haiku-5-5`), para o YAML valer quando
     ninguém definir a variável. Modelo por tarefa por variável de ambiente: campos
     `LLM_MODELO_RELATORIO_PAGINA` (agora) e `LLM_MODELO_DJEN_PROCESSO` (Fase 8) nas Settings,
     com `os.environ` como reserva para tarefas futuras.
  5. `versao_prompt` e `max_tokens_saida` vêm do `modelos.yaml` (por tarefa).
     `VERSAO_PROMPT` e `LLM_MAX_TOKENS_SAIDA` das Settings ficam só como reserva (o backend da API
     usa `LLM_MAX_TOKENS_SAIDA` quando chamado sem `max_tokens`). Nenhum dos dois está no `.env`.
  6. `TarefaIA.verificar(resposta, entrada, preparacao)` recebe também a preparação (desvio da
     seção 4.3, que tinha só 2 parâmetros): a conferência de trechos do relatório de página é
     feita contra o texto **enviado** à IA (já cortado), como antes.
  7. `claude_cli` ignora `max_tokens` (o `claude -p` não tem essa opção); o limite fica só no prompt.
  8. A tarefa `djen_processo` entra no `modelos.yaml` na Fase 8, junto com o prompt dela.
- Alternativas consideradas: editar `tests/fakes.py` para aceitar `max_tokens` (descartado: a
  Fase 6 exige os testes antigos sem edição).
- Evidência: 122 testes antigos sem edição + 22 novos (`tests/test_fase6_motor.py`).
  `python -m app analisar https://example.com` (Jina do cache, 0 tokens; 1 chamada Haiku pela
  assinatura) gerou os mesmos arquivos, chaves de `metadados.json`/`relatorio.json`, modelo,
  versão do prompt e conteúdo extraído que a execução `saidas/2026-12-10/013423_example_com`.
  `.env.example`: `LLM_MODELO` ficou comentado (definido, ele passaria por cima do YAML).


### D-049 — Número de processo real retirado do `SISTEMA_DJEN.md`
- Data: 2026-12-10 | Fase: 6 | Autor: Claude Code
- Status: aceita
- Contexto: a seção 5.1 citava o número real de um processo da amostra de 2026-12-10, contra a
  regra da seção 10 (repositório público). Achado pelo cruzamento do `git diff --cached` com
  `data/amostras/djen/` antes do commit da Fase 6.
- Decisão: o texto passou a dizer que os números reais são lidos de `data/amostras/djen/` no
  teste e nunca escritos em arquivo versionado. O cruzamento (hash, id, número e nomes das
  amostras contra o diff) será repetido antes de cada commit das Fases 7 a 9.


### D-050 — Fase 7: detalhes da fonte DJEN
- Data: 2026-12-10 | Fase: 7 | Autor: Claude Code
- Status: aceita
- Decisão:
  1. `processo_cnj.tribunal`: além da tabela da seção 5.1, `J=5` com `TR=00` → `TST`, `J=6` com
     `TR=00` → `TSE`, `J=7` → `STM`, `J=9` (militar estadual) → `TJMMG`, `TJMRS`, `TJMSP`
     (siglas conferidas em `/comunicacao/tribunal`). Trabalho e federal sem zero à esquerda
     (`TRT5`, `TRF1`), como no DJEN.
  2. Limpeza do texto: as tags são tratadas **antes** do `html.unescape` (a seção 5.4 diz o
     contrário). Motivo: um `&lt;` no texto viraria `<` e poderia ser apagado como tag.
  3. Ritmo: o intervalo mínimo e a janela de 60 s ficam num objeto único por processo; o lock
     assíncrono é recriado quando muda o event loop (testes e CLI usam loops diferentes). A
     janela é estimada pelas horas das requisições dos últimos 60 s (a API não informa o início).
  4. Pastas: `HHMMSS_djen_processo_<numero formatado>`, `HHMMSS_djen_oab_<UF><numero>`,
     `HHMMSS_djen_parte_<tribunal>_<hash8>` e `HHMMSS_djen_livre_<hash8>`. O nome da parte não vai no nome
     da pasta, embora `saidas/` esteja fora do git.
  5. Na Fase 7 os comandos `djen processo|oab|parte` rodam sempre sem IA. Sem `--sem-ia` eles
     avisam que a análise por IA chega na Fase 8. Ainda não gravam linha no `indice.csv`: as
     colunas novas do índice são da Fase 8.
  6. `custos --por url` passa a ignorar as linhas do DJEN já agora (o `target` é um hash). O
     agrupamento `--por fluxo` fica para a Fase 8.
  7. `User-Agent`: `bot-aed/<versão>`, mais `(+<DJEN_CONTATO>)` só se o `.env` tiver
     `DJEN_CONTATO`. O sistema nunca preenche esse campo sozinho.
  8. O cliente tem um método de baixo nível (`requisitar`) para o script de reconhecimento
     testar parâmetros fora da `ConsultaDJEN` (ex.: página além do fim). Mesmo ritmo, mesmo
     registro e mesmo ponto único de saída.


### D-051 — Teste de arquitetura aceita `httpx` também no cliente do DJEN
- Data: 2026-12-10 | Fase: 7 | Autor: Claude Code
- Status: aceita
- Contexto: `test_so_jina_py_chama_o_jina` (Fase 3) proibia `import httpx` fora do `jina.py`. O
  `SISTEMA_DJEN.md` (5.3) e o `CLAUDE.md` passaram a ter um segundo ponto de saída HTTP:
  `app/fontes/djen/cliente.py`.
- Decisão: o teste antigo foi editado (a exigência de "sem edição" valia para a Fase 6) para
  aceitar exatamente esses dois arquivos. Um teste novo da Fase 7 garante que o endereço do
  DJEN só aparece em `config.py` (valor padrão) e que só `cliente.py` faz requisições ao DJEN.
- Alternativas consideradas: importar `httpx` de outro jeito para escapar do teste (descartado:
  esconderia a regra em vez de atualizá-la).


### D-052 — Reconhecimento ao vivo do DJEN (Fase 7): respostas das 7 perguntas
- Data: 2026-12-10 | Fase: 7 | Autor: Claude Code
- Status: aceita
- Contexto: `scripts/reconhecer_djen.py`, com 13 requisições, a partir de 1 comunicação do TJBA de
  09/12/2026 tirada das amostras. A parte tinha 8 palavras e acento; o advogado não tinha acento.
  Respostas completas em `data/amostras/djen/2026-12-10/reconhecimento/` (fora do git).
- Resultados:
  1. `nomeParte`: o nome exato, só as 2 primeiras palavras e o nome em minúsculas sem acento
     acham a comunicação (count 1 em todos, no tribunal e no dia). A busca é **parcial** e
     **ignora maiúsculas e acentos**. Não dá para saber se é prefixo ou "contém".
  2. `nomeAdvogado`: igual (exato, 2 primeiras palavras e minúsculas acham). O acento não foi
     testado, porque o nome não tinha.
  3. Intervalo com `siglaTribunal` + `numeroOab`: 30 dias → 200 (count 39); 90 dias → 200
     (count 114). A API aceita **pelo menos 90 dias**.
  4. `numeroProcesso` + intervalo **funciona**: no dia da publicação, count 1; nos 30 dias antes,
     count 0. Sem datas o processo tem 6 comunicações.
  5. `texto` + `numeroOab` **funciona** (200, acha a comunicação). Não ficou provado que o
     `texto` restringe, porque a OAB sozinha no dia também trouxe só 1.
  6. `pagina` além do fim (página 50 de um processo com count 6): **200 com `items` vazio** e o
     `count` mantido. O cliente já para na página vazia.
  7. `x-ratelimit-limit`: **20** em todas as respostas. O ritmo de 3,2 s (≈ 18/min) continua.
- Decisão (ajustes de padrão):
  - Os padrões da seção 5 ficam como estão: o intervalo máximo continua em 30 dias
    (`DJEN_MAX_DIAS_INTERVALO`), por escolha do sistema e não da API. Pode subir até 90 se o
    usuário quiser.
  - Como a busca por nome é parcial e ignora acentos, o aviso de homônimos da consulta por parte
    é obrigatório (já está no `resumo.md`). O mínimo de 2 palavras continua.
- Consumo: 13 requisições do reconhecimento + 1 do teste de um processo real ao vivo (`djen
  processo <número da amostra> --sem-ia`: 6 comunicações, 1 requisição) = **14 de 15**. Todas
  com HTTP 200 e registradas em `external_calls` (custo 0, `target` com hash).


### D-053 — Fase 8: detalhes da tarefa `djen_processo`, do fluxo e da saída
- Data: 2026-12-10 | Fase: 8 | Autor: Claude Code
- Status: aceita
- Decisão:
  1. Prompt `djen_processo_v1` igual à seção 6.2. Limites (15 comunicações, 6 pontos) aplicados
     no schema como no relatório de página: o excesso é cortado e anotado em `limitacoes`, sem
     erro de formato.
  2. Verificação (6.3), com falhas contadas por tipo: `id`, `trecho`, `data`, `evento`, `prazo`,
     `cancelada`. Um item que cita uma comunicação cancelada fica como não verificado. A data do
     evento vinda da IA é aceita em `AAAA-MM-DD`, `DD/MM/AAAA` ou por extenso e conferida no texto
     em `20/01/2027`, `20.01.2027`, `20 de janeiro de 2027` e `20 janeiro 2027` (dia com ou sem
     zero). A hora é conferida em `09:30`, `9:30`, `9h30`, `09h30` e `09:30 h`. O prazo é
     conferido pela quantidade, em número ou por extenso até 30, a até 60 caracteres de
     "prazo", "dia", "hora" ou "mes". Também se confere o `ultimo_ato` (id e data), como tipo
     `ultimo_ato`.
  3. Corte por tamanho: as comunicações (canceladas inclusive) entram da mais recente para a mais
     antiga até o limite estimado. A mais recente entra sempre, mesmo se passar do limite. Nenhuma
     comunicação é cortada no meio.
  4. Processamento sequencial dos processos. `DJEN_CONCORRENCIA_IA` (opcional na seção 7.1) não
     foi implementado agora.
  5. `external_calls` ganha a coluna `feature` (migração automática, `ALTER TABLE` se faltar).
     `custos --por fluxo` agrupa pela `feature`: `analise_url` aparece como `pagina_web`, e as
     linhas antigas do Jina sem `feature` contam como `pagina_web`.
  6. Índice: colunas `fluxo` e `consulta` no fim. Se o cabeçalho do `indice.csv` existente for o
     antigo, ele é renomeado para `indice_ate_AAAA-MM-DD.csv` (data de Brasília) e um novo é
     começado. Linha por processo analisado (`consulta` = `processo:NNNNNNN-DD...`) e, nas
     consultas por OAB, parte ou livre, uma linha de resumo da consulta.
  7. Custo por processo = soma de `llm_calls` com o `agent_run_id` daquele processo (inclui novas
     tentativas e chamadas com erro). Custo da consulta = totais do `trace_id`.
  8. Consulta por processo: a pasta tem os arquivos do processo na raiz (seção 7.2). Se vier
     mais de um processo, o que não deve acontecer, usa-se o formato com `processos/`.
  9. Com a Fase 8, `djen processo|oab|parte` passam a usar a IA por padrão (`--sem-ia` desliga)
     e o relatório da consulta por processo se chama `relatorio.md`. Dois testes da Fase 7 que
     conferiam o comportamento provisório (aviso de "Fase 8" e `resumo.md` no erro) foram
     atualizados. `--sem-ia` não grava linha no índice.
- Evidência (teste manual com `claude_cli` real, Haiku, nas fixtures sintéticas; DJEN simulado;
  `scripts/testar_djen_fixtures.py`):
  - processo (4 comunicações, 1 cancelada): `ok`, 1 tentativa, 3.116 tokens de entrada + 5.319
    de saída. Custo informado US$ 0,003283; via API sem cache US$ 0,002971. 0 falhas de
    conferência. Audiência e prazo de 5 dias conferidos; a cancelada ficou de fora da situação; o
    prazo de recurso apareceu só como sugestão, com fundamento.
  - OAB (3 processos, TJBA e TRT5, com edital): 3 `ok`, total US$ 0,005497 (média US$ 0,001832
    por processo), 0 falhas de conferência.
  - O `saidas/indice.csv` antigo foi arquivado como `indice_ate_2026-12-10.csv` (item 6).


### D-054 — Fase 9: casos reais, OAB das amostras e aviso de publicações fora da linha do tempo
- Data: 2026-12-10 | Fase: 9 | Autor: usuário + Claude Code
- Status: aceita
- Decisão:
  1. OAB do caso real (P-11): **o usuário escolheu usar uma OAB das amostras** (a mesma do
     reconhecimento da Fase 7, D-052), em vez de uma própria. O número fica só em `data/`.
  2. Casos escolhidos de forma determinística em `scripts/fase9_djen.py`, a partir das
     amostras de 2026-12-10: 3 processos (texto curto, médio e o mais longo, de 18 mil
     caracteres), os mesmos 3 com Sonnet (DJEN pelo cache), 1 parte de um edital (`meio=E`, 30
     dias, até 5 processos), 1 número fictício com DV válido (sem resultado) e a OAB (até 10
     processos). O script trava em 60 requisições e 30 processos.
  3. Problema encontrado no processo A (21 comunicações): a IA lista no máximo 15 itens e a linha
     do tempo não avisava que faltavam publicações. O `relatorio.md` agora diz quantas
     publicações enviadas ficaram fora e a data da mais antiga (teste em `test_fase8_djen_ia.py`).
  4. Conferidor: a data por extenso aceita o número também por extenso entre parênteses ("dia 5
     ( cinco ) de abril de 2027"), que antes dava falso negativo no evento.
  5. Último ato: o prompt (igual à especificação) pede só `"data"`, e a IA às vezes dá a data do
     ato, citada no texto, em vez da data de publicação. O conferidor aceita as duas, desde que
     a data esteja no texto daquela publicação. O relatório mostra sempre a data de publicação
     tirada da fonte (`UltimoAto.data_publicacao`) e, se diferente, "(ato de DD/MM/AAAA)". Ao
     conferir de novo, offline, os relatórios reais, as 3 falhas do caso OAB caíram para 0.
  6. `djen_processo.max_tokens_saida` passou de 3000 (especificação, seção 4) para **6000**. O
     JSON final dos processos longos tem cerca de 3.200 a 3.800 tokens, e o Sonnet informou até
     5.488 de saída: pela API, o teto de 3000 cortaria o relatório (`erro_formato`). O
     `claude_cli` ignora esse teto.
  7. Comparação de modelos (3 processos): o Sonnet custa 9,7× mais (US$ 0,23 contra US$ 0,024),
     é 2,3× mais rápido e tem pontos de atenção melhores em decisões longas de 2º grau, com as
     mesmas 0 falhas de conferência. **O Haiku continua como padrão**; o Sonnet fica opcional por
     `--modelo`/`LLM_MODELO_DJEN_PROCESSO`.
- Evidência: `experimentos/2026-12-10-djen/RESULTADOS.md` e `metricas.json`. Foram 7 requisições
  ao DJEN (teto 60), 1 delas HTTP 500 resolvida pela nova tentativa, e 14 processos analisados
  (teto 30).


### D-055 — Separação do projeto em núcleo, web e djen (opção A: mesmo repositório)
- Data: 2026-12-10 | Fase: pós-9 | Autor: usuário + Claude Code
- Status: aceita
- Contexto: o usuário pediu para separar a parte de extração de sites (Jina) da parte do DJEN.
  Foram apresentadas três opções: (A) pacotes separados no mesmo repositório, (B) três pacotes
  instaláveis e (C) dois repositórios. O usuário escolheu a **A**, que também é o primeiro passo
  de B e C.
- Decisão:
  1. Estrutura:
     - `app/nucleo/` é o que as duas partes usam: `config.py`, `formato.py`, `gravar.py`,
       `cli.py` (custos), `usage/` (context, pricing, store) e `ia/` (backends, modelos, motor,
       verificacao, tarefa, schema_base, prompts);
     - `app/web/` é a extração de sites: `extracao/`, `orcamento.py` (cota do Jina), `schema.py`,
       `relatorio_pagina.py`, `fluxo.py`, `render.py`, `cli.py`, `api.py` e `dependencias.py`;
     - `app/djen/` é o DJEN: `processo_cnj.py`, `cliente.py`, `cache.py`, `consulta.py`,
       `modelos.py`, `normalizar.py`, `schema.py`, `tarefa.py`, `fluxo.py`, `render.py`,
       `cli.py`, `api.py` e `dependencias.py`;
     - em `app/` ficam só os pontos de entrada, que montam as partes: `__init__.py` (VERSAO),
       `__main__.py` (CLI) e `api.py` (FastAPI com um router por parte).
  2. Regra de dependência, garantida por teste (`tests/test_arquitetura.py`): `nucleo` não
     importa `web` nem `djen`, e `web` e `djen` não importam um do outro. Só `app/__main__.py` e
     `app/api.py` conhecem as duas partes. Os 5 empréstimos que o DJEN fazia da parte web foram
     para o núcleo:
     - `usd`, `inteiro`, `para_brasilia` e `BRASILIA` → `nucleo/formato.py`;
     - `fmt_int` e `fmt_usd` → `nucleo/formato.py`;
     - `_Base` e os validadores de enum e de lista → `nucleo/ia/schema_base.py`;
     - `carregar_prompt` → `nucleo/ia/prompts.py`.
     O teste novo achou mais uma dependência escondida: o `gravar.py` do núcleo usava `slug_url`,
     da parte web. A pasta com o nome da URL passou a ser montada no fluxo web
     (`criar_pasta_nomeada(..., slug_url(url), ...)`) e o `criar_pasta` saiu do núcleo.
  3. Continuam compartilhados, como antes: um `.env` e uma classe `Settings`, um
     `data/usage.db` (custo total num lugar só), `config/modelos.yaml`, `config/pricing.yaml`,
     `prompts/`, `saidas/` e `indice.csv` (coluna `fluxo`). O `store` continua com as consultas
     da cota do Jina, que são SQL sobre a tabela comum e não importam a parte web.
  4. Ligar e desligar partes: `PARTES=web,djen` no `.env` (padrão: as duas). A CLI e a API só
     registram os comandos e as rotas das partes ligadas.
  5. As fachadas de compatibilidade `app/pipeline.py` e `app/ia/subagente.py` (D-044, D-048)
     foram removidas. Os testes e os scripts importam dos módulos novos. O fluxo web passa a
     buscar `criar_backend` na hora da chamada, como o fluxo do DJEN.
  6. Testes divididos em `tests/nucleo/`, `tests/web/` e `tests/djen/`. A mudança neles é só de
     caminhos (imports, `from ..fakes`, alvos de `monkeypatch`); a lógica fica igual. A exceção
     é `test_fachadas_reexportam_o_codigo_novo`, removido junto com as fachadas: no lugar dele,
     `tests/test_arquitetura.py` confere que os caminhos antigos não existem mais (239 + 22 novos
     = 261 testes). As regras
     de "um só ponto de saída" para o Jina, o DJEN e a IA seguem, com os caminhos novos
     (`app/web/extracao/jina.py`, `app/djen/cliente.py` e `app/nucleo/ia/backends.py`).
  7. `CLAUDE.md` atualizado com os caminhos novos. `SISTEMA.md` e `SISTEMA_DJEN.md` ganham uma
     nota no topo apontando para o mapa de caminhos abaixo. `experimentos/` não muda.
- Evidência:
  - `python -m app analisar https://example.com` funcionou com o Jina vindo do cache (0 tokens).
  - `scripts/testar_djen_fixtures.py --so processo` funcionou com o Haiku real, com 0 falhas de
    conferência.
  - Com `PARTES=djen`, a CLI só oferece `custos` e `djen`.
- Mapa de caminhos (antigo → novo):
  - `app/config.py` → `app/nucleo/config.py`
  - `app/usage/{context,pricing,store}.py` → `app/nucleo/usage/`
  - `app/usage/budget.py` → `app/web/orcamento.py`
  - `app/ia/{backends,modelos,motor,verificacao}.py` → `app/nucleo/ia/`
  - `app/ia/tarefas/base.py` → `app/nucleo/ia/tarefa.py`
  - `app/saida/gravar.py` → `app/nucleo/gravar.py`
  - `app/extracao/*` → `app/web/extracao/*`
  - `app/ia/schema.py` → `app/web/schema.py`
  - `app/ia/tarefas/relatorio_pagina.py` → `app/web/relatorio_pagina.py`
  - `app/fluxos/pagina_web.py` (e a fachada `app/pipeline.py`) → `app/web/fluxo.py`
  - `app/saida/render.py` → `app/web/render.py`
  - `app/cli_analise.py` → `app/web/cli.py`
  - `app/fontes/processo_cnj.py` → `app/djen/processo_cnj.py`
  - `app/fontes/djen/*` → `app/djen/*`
  - `app/ia/schema_djen.py` → `app/djen/schema.py`
  - `app/ia/tarefas/djen_processo.py` → `app/djen/tarefa.py`
  - `app/fluxos/djen.py` → `app/djen/fluxo.py`
  - `app/saida/render_djen.py` → `app/djen/render.py`
  - `app/cli_djen.py` → `app/djen/cli.py`
  - `app/dependencias.py` → `app/web/dependencias.py` e `app/djen/dependencias.py`
  - `app/cli.py` → `app/nucleo/cli.py` (custos) e `app/web/cli.py` (orçamento)


### D-056 — Núcleo e DJEN funcionam sem a parte web (para importar em outro projeto)
- Data: 2026-12-10 | Fase: pós-9 | Autor: usuário + Claude Code
- Status: aceita
- Contexto: o usuário vai importar o núcleo e o DJEN em outro projeto. Montei esse cenário numa
  pasta temporária com `app/nucleo`, `app/djen`, `config/`, `prompts/djen_processo_v1.md` e os
  testes do DJEN, sem `app/web`. Os 73 erros que apareceram vinham da estrutura dos testes, e não
  do código.
- Decisão:
  1. `Settings.partes_ligadas` considera só as partes pedidas em `PARTES` que existem no projeto.
     Com o padrão `web,djen` e sem a parte web, a CLI e a API ligam só o DJEN.
  2. `tests/conftest.py` só zera a guarda do Jina se a parte web existir.
  3. Os testes que dependem da parte web ou do `SISTEMA_DJEN.md` são pulados quando eles faltam.
     O `test_arquitetura.py` aceita um projeto sem `web`.
- Evidência na cópia isolada:
  - 112 testes passando e 7 pulados;
  - `python -m app --help` lista só `custos` e `djen`, e a API só expõe as rotas `/djen/*`;
  - a resolução de modelos funcionou (haiku, sonnet, opus e id completo; modelo sem preço
    recusado);
  - uma análise real (DJEN simulado, Haiku pela assinatura) gravou o `usage.db` e as saídas nas
    pastas `data/` e `saidas/` do próprio projeto novo.

---

## Pendências de confirmação

| # | Pergunta | Como confirmar | Resultado |
|---|---|---|---|
| P-1 | O desconto no painel do Jina é igual ao `x-usage-tokens`? | O usuário compara o painel com `python -m app orcamento` | — |
| P-2 | Com `X-Max-Tokens`, o Jina cobra só o conteúdo devolvido? | Comparar o painel antes e depois de uma página grande | — |
| P-3 | A chave do Jina foi colada no chat em 2026-12-10 | Gerar uma chave nova no painel e trocar no `.env` | 2026-12-10: o usuário optou por manter a chave atual (já está no `.env`). Trocar se houver consumo estranho no painel. |
| P-4 | Preço do Jina (US$ 0,05/milhão) veio de fontes secundárias | Conferir no painel do Jina | — |
| P-5 | Os transcripts em `experimentos/` (no git) contêm o e-mail do usuário (D-016) | Decidir antes de enviar o repositório a um remoto (GitHub etc.) | 2026-12-10: o usuário escolheu tirar os 2 arquivos do git (D-041). |
| P-6 | Mínimo de **200** caracteres de texto visível na regra de qualidade (a SISTEMA.md dizia 400) (D-025) | Aprovar ou pedir outro valor (`MIN_CARACTERES_UTEIS` em `app/extracao/qualidade.py`) | — |
| P-7 | Estimativa de **1,5** caracteres por token na entrada da IA (a SISTEMA.md dizia 2,0) (D-038) | Aprovar ou mudar `LLM_CARACTERES_POR_TOKEN` no `.env` | — |
| P-8 | Tirar as URLs dos links antes de enviar a página à IA (economiza muito em páginas como a Wikipedia; muda a entrada) | Decidir se vale implementar (está em "Próximas etapas" da SISTEMA.md) | — |
| P-9 | Mandar `X-No-Cache: true` na nova tentativa com shadow DOM (D-039) | Aprovar (gasta tokens só nas páginas que já falharam) | — |
| P-10 | Status extra `erro_ia` e pastas com horário de Brasília (D-031, D-032) | Só conferir | — |
| P-11 | OAB para o teste real da Fase 9 (SISTEMA_DJEN.md) | O Claude Code pergunta ao usuário antes de consultar | Usuário escolheu uma OAB das amostras (D-054) |
| P-12 | Uso do DataJud: interno/acadêmico ou produto comercial? (termo de uso, D-047) | Decisão do usuário | — |

---

## Log de consumo do Jina (chamadas reais)

| Data | Fase | URL / origem | Tokens | Acumulado | Observação |
|---|---|---|---|---|---|
| 2026-12-09 | experimento | 3 páginas (CDC, Lei 14.181, Wikipedia CDC) | 0 | 0 | sem chave (não conta na cota) |
| 2026-12-10 | experimento | 13 sites de teste | 228.067 | 228.067 | com chave; Wikipedia "Brasil" = 163.440 |
| 2026-12-10 | 5 | https://www.mercadolivre.com.br/ (nova tentativa: shadow DOM + browser, teto 30.000) | 72 | 228.139 | ainda insuficiente; Jina serviu snapshot do próprio cache (D-039) |
| 2026-12-10 | 5 | https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/decreto/d7962.htm (teto 30.000) | 1.994 | 230.133 | ok, relevância alta |
| 2026-12-10 | 5 | https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html (teto 10.000) | 392 | 230.525 | ok |
| 2026-12-10 | 5 | https://www.python.org/privacy/ (teto 25.000) | 667 | 231.192 | ok; redireciona para policies.python.org |
| | | **Total da Fase 5** | **3.125** | | limite da fase: 100.000 |
