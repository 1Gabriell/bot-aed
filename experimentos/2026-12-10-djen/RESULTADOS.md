# Fase 9 — testes reais do DJEN (2026-12-10)

DJEN ao vivo e IA pela assinatura (`LLM_BACKEND=claude_cli`). Script: `scripts/fase9_djen.py`.
Métricas por caso e por processo em `metricas.json`. **Sem dados pessoais:** os processos
aparecem como A, B e C. Os números reais, as OABs, os nomes e os relatórios ficam só em `data/` e
`saidas/`, fora do git.

## Orçamento

| Item | Usado | Teto |
|---|---|---|
| Requisições ao DJEN na fase | 7, uma delas HTTP 500 com nova tentativa | 60 |
| Processos analisados pela IA | 14 (11 Haiku + 3 Sonnet) | 30 |
| Custo informado da IA | US$ 0,269051 | — |
| Custo da IA via API sem cache | US$ 0,212748 | — |
| Tempo total, somando os casos | 346 s | — |

O DJEN é gratuito (US$ 0). Na comparação, o Sonnet leu o DJEN do cache, sem novas requisições.

## Casos

| Caso | Status | Comunicações | Processos | Analisados | Req. DJEN | Tokens IA (entrada + saída) | Custo informado (US$) | Via API sem cache (US$) | Falhas de conferência | Tempo (s) |
|---|---|---|---|---|---|---|---|---|---|---|
| Processo A (Haiku) | ok | 21 | 1 | 1 | 1 | 7.112 + 11.315 | 0,006853 | 0,006369 | 0 | 47,3 |
| Processo B (Haiku) | ok | 3 | 1 | 1 | 1 | 2.733 + 3.836 | 0,002238 | 0,002191 | 0 | 19,3 |
| Processo C (Haiku) | ok | 6 | 1 | 1 | 1 | 21.624 + 21.181 | 0,014688 | 0,012753 | 0 | 94,8 |
| Processo A (Sonnet) | ok | 21 | 1 | 1 | 0 (cache) | 7.094 + 4.020 | 0,068572 | 0,054388 | 0 | 22,4 |
| Processo B (Sonnet) | ok | 3 | 1 | 1 | 0 (cache) | 2.712 + 1.958 | 0,025771 | 0,025004 | 0 | 13,4 |
| Processo C (Sonnet) | ok | 6 | 1 | 1 | 0 (cache) | 21.601 + 5.488 | 0,136627 | 0,098082 | 0 | 33,2 |
| Parte, `meio=E`, 30 dias | ok | 2 | 2 | 2 | 2 (1 erro 500 + 1 nova tentativa) | 6.535 + 8.388 | 0,005047 | 0,004848 | 0 | 42,2 |
| Sem resultado (número fictício com DV válido) | vazio | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 2,7 |
| OAB, últimos 7 dias | ok | 7 | 6 | 6 | 1 | 15.020 + 15.223 | 0,009254 | 0,009114 | 3 medidas (evento 1, último ato 2); 0 após a correção | 70,8 |

Como os processos foram escolhidos (determinístico, a partir das amostras de 2026-12-10):
- **A:** texto curto, mas o processo tem 21 publicações.
- **B:** texto médio.
- **C:** edital com uma decisão de 2º grau de cerca de 18 mil caracteres.

A OAB é de um advogado das amostras, escolhida pelo usuário (D-054). Todos os casos geraram pasta;
o caso sem resultado gerou relatório "nada publicado" sem chamar a IA. Nenhum caso quebrou o
processo.

**Custo por processo com Haiku (11 processos):**
- custo informado: mediana US$ 0,002238 (mín. 0,001158; máx. 0,014688);
- via API sem cache: mediana US$ 0,002154.

## Problemas encontrados e o que mudou

1. **Publicações fora da linha do tempo.** O processo A tem 21 publicações, e a IA lista no
   máximo 15, priorizando as mais recentes. O relatório não avisava que faltavam publicações.
   Agora a seção "Limitações" diz quantas publicações enviadas ficaram fora e a data da mais
   antiga delas.
2. **Falso negativo na data do evento** (caso OAB). A data estava escrita "dia 5 ( cinco ) de
   abril de 2027", e o conferidor não aceitava o número por extenso entre parênteses. Corrigido,
   com teste.
3. **Último ato com a data do ato** (caso OAB, 2 processos). O prompt pede só `"data"`, e a IA
   deu a data do ato, citada no texto da publicação, em vez da data de publicação.
   - O conferidor agora aceita as duas.
   - O relatório mostra sempre a data de publicação tirada da fonte e, se for diferente, a data
     do ato.
   - O prompt não mudou: continua igual à especificação.
   - Ao conferir de novo, offline, os relatórios já gerados, as 3 falhas medidas caíram para 0 e
     os outros casos continuaram com 0.
4. **Teto de saída baixo para a API.** O JSON final dos processos A e C tem cerca de 3.200 a
   3.800 tokens, e o Sonnet informou 4.020 e 5.488 tokens de saída. O teto da tarefa
   (`max_tokens_saida: 3000`) não afeta o `claude_cli`, que o ignora, mas pela API cortaria esses
   relatórios e daria `erro_formato`. O teto subiu para 6.000 em `config/modelos.yaml`.
5. **HTTP 500 passageiro do DJEN** na consulta por parte. A nova tentativa automática do cliente
   resolveu, e o erro ficou registrado em `external_calls`.

## Comparação Haiku × Sonnet (processos A, B e C)

| | Haiku | Sonnet |
|---|---|---|
| Custo informado (3 processos) | US$ 0,023779 | US$ 0,230971 (9,7×) |
| Via API sem cache | US$ 0,021313 | US$ 0,177474 |
| Tempo (3 processos) | 161 s | 69 s |
| Tokens de saída informados | 36.332 | 11.466 |
| Itens na linha do tempo | 15 / 3 / 6 | 15 / 3 / 6 |
| Falhas de conferência | 0 | 0 |
| Tentativas | 1 em cada | 1 em cada |

Leitura dos relatórios, sem reproduzir conteúdo:
- **Mesma estrutura e mesma situação nos três processos.** Os dois modelos acertaram a fase
  processual, o último ato e os prazos citados no texto. Puseram prazo legal só como sugestão,
  com fundamento.
- **Sonnet melhor nos casos difíceis:**
  - No processo C, explicou que a decisão de 2º grau corrigiu as taxas da sentença. O Haiku
    tratou a diferença como "divergência" a conferir.
  - No processo A, o Sonnet alertou para um prazo possivelmente em curso desde a publicação mais
    recente. Os pontos de atenção do Haiku foram mais genéricos.
- **Saída do Haiku.** O Haiku informa 2 a 6 vezes mais tokens de saída que o tamanho do JSON
  entregue, provavelmente raciocínio interno no `claude_cli`. Isso pesa no custo e no tempo,
  mas mesmo assim ele custa cerca de 1/10 do Sonnet.

**Conclusão:** manter o **Haiku como padrão** da tarefa `djen_processo` e usar `--modelo sonnet`
(ou `LLM_MODELO_DJEN_PROCESSO=sonnet`) quando houver decisões longas de 2º grau ou quando a
qualidade dos pontos de atenção importar mais que o custo.
