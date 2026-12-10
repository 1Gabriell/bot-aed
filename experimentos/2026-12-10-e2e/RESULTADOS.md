# Fase 5 — Testes reais de ponta a ponta

Data: 2026-12-10 (horário de Brasília: 01:34 a 01:40). Backend `claude_cli` (assinatura),
Claude Code 2.1.341, prompt `subagente_juridico_v1`. Uma execução por combinação (n=1).

## Como reproduzir

```bash
.venv/bin/python scripts/seed.py
# 1. 13 sites do cache (teto do Jina por processo: D-036)
JINA_MAX_TOKENS_POR_PAGINA=30000 JINA_MAX_TOKENS_POR_EXECUCAO=30000 \
  .venv/bin/python -m app lote experimentos/2026-12-10-e2e/urls_13_sites_cache.txt --modelo haiku
# 2. extrações novas, uma por processo (gastam tokens do Jina, a não ser que já estejam no cache)
JINA_MAX_TOKENS_POR_PAGINA=30000 JINA_MAX_TOKENS_POR_EXECUCAO=30000 .venv/bin/python -m app analisar https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/decreto/d7962.htm
JINA_MAX_TOKENS_POR_PAGINA=10000 JINA_MAX_TOKENS_POR_EXECUCAO=10000 .venv/bin/python -m app analisar https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html
JINA_MAX_TOKENS_POR_PAGINA=25000 JINA_MAX_TOKENS_POR_EXECUCAO=25000 .venv/bin/python -m app analisar https://www.python.org/privacy/
# 3. comparação com Sonnet (do cache)
.venv/bin/python -m app analisar https://books.toscrape.com --modelo sonnet   # idem gov.br e amazon
# tabela abaixo
.venv/bin/python experimentos/2026-12-10-e2e/tabela.py --desde 2026-12-10T04:34:00Z
```

Logs brutos: `lote_13_sites.log`, `wikipedia_reanalise_1_5.log`, `nova_*.log`, `comparacao_sonnet.log`.

## Resultado

**As 16 URLs têm pasta em `saidas/2026-12-10/`**: 15 relatórios (14 completos e 1 parcial) e
1 falha de extração explicada (Mercado Livre, sem chamar a IA). Nenhuma execução quebrou o
processo. O JSON veio válido na primeira tentativa em todas as 19 chamadas à IA da fase (nenhuma nova
tentativa, nenhum `erro_formato`).

**Consumo do Jina na fase: 3.125 tokens** (limite da fase: 100.000). Total registrado:
231.192 de 10.000.000 (restante 9.768.808).

| Chamada real | Tokens | Resultado |
|---|---|---|
| Mercado Livre, nova tentativa (shadow DOM + browser) | 72 | ainda insuficiente |
| Decreto 7.962/2013 (planalto.gov.br) | 1.994 | ok |
| Página de produto (books.toscrape) | 392 | ok |
| Política de privacidade (python.org → policies.python.org) | 667 | ok |

### Tabela por URL (última análise de cada URL e modelo)

"Custo informado" = Jina + IA como o Claude Code informa (com cache de 1h). "Custo API s/ cache"
= Jina + o que a API cobraria por essa página, sem prompt caching (o cenário de produção).
"Trechos não verif." é o valor gravado na hora; veja a rechecagem com a regra da D-040 em
"Problemas encontrados".

| URL | Modelo | Status | Tokens Jina | Do cache? | Jina cobrado agora | Tokens IA (entrada+saída) | Custo informado (US$) | Custo API s/ cache (US$) | Relevância | Trechos não verif. | Pasta |
|---|---|---|---|---|---|---|---|---|---|---|---|
| https://example.com/ | haiku-5-5 | ok | 341 | sim | 0 | 2.096+921 | 0,000553 | 0,000670 | nenhuma | 0 | `saidas/2026-12-10/013423_example_com` |
| https://books.toscrape.com/ | haiku-5-5 | ok | 2.681 | sim | 0 | 5.706+1.703 | 0,000980 | 0,001422 | nenhuma | 0 | `saidas/2026-12-10/013432_books_toscrape_com` |
| https://quotes.toscrape.com/ | haiku-5-5 | ok | 429 | sim | 0 | 2.378+858 | 0,000708 | 0,000667 | nenhuma | 0 | `saidas/2026-12-10/013437_quotes_toscrape_com` |
| https://www.scrapethissite.com/pages/simple/ | haiku-5-5 | ok | 7.651 | sim | 0 | 12.701+1.270 | 0,002979 | 0,001905 | nenhuma | 0 | `saidas/2026-12-10/013445_scrapethissite_com_pages_simple` |
| https://quotes.toscrape.com/js/ | haiku-5-5 | ok | 251 | sim | 0 | 2.084+987 | 0,000714 | 0,000702 | nenhuma | 0 | `saidas/2026-12-10/013451_quotes_toscrape_com_js` |
| https://webscraper.io/test-sites/e-commerce/allinone | haiku-5-5 | ok | 312 | sim | 0 | 2.210+1.286 | 0,000889 | 0,000864 | baixa | 2 | `saidas/2026-12-10/013457_webscraper_io_test_sites_e_commerce_allinone` |
| https://webscraper.io/test-sites/e-commerce/ajax | haiku-5-5 | ok | 321 | sim | 0 | 2.239+2.567 | 0,001535 | 0,001507 | baixa | 0 | `saidas/2026-12-10/013509_webscraper_io_test_sites_e_commerce_ajax` |
| https://pt.wikipedia.org/wiki/Brasil | haiku-5-5 | parcial (28,9%) | 163.440 | sim | 0 | 78.562+1.044 | 0,016038 | 0,008378 | baixa | 2 | `saidas/2026-12-10/013734_pt_wikipedia_org_wiki_brasil` |
| https://www.gov.br/pt-br | haiku-5-5 | ok | 5.402 | sim | 0 | 10.865+2.666 | 0,003310 | 0,002420 | media | 0 | `saidas/2026-12-10/013530_gov_br_pt_br` |
| https://www.ibge.gov.br/ | haiku-5-5 | ok | 16.931 | sim | 0 | 26.710+2.011 | 0,006151 | 0,003677 | baixa | 4 | `saidas/2026-12-10/013539_ibge_gov_br` |
| https://www.python.org/about/ | haiku-5-5 | ok | 4.435 | sim | 0 | 8.588+3.469 | 0,003256 | 0,002593 | baixa | 0 | `saidas/2026-12-10/013555_python_org_about` |
| https://www.mercadolivre.com.br/ | - | falha_extracao | 72 | não | 72 | - | 0,000004 | 0,000004 | - | 0 | `saidas/2026-12-10/013556_mercadolivre_com_br` |
| https://www.amazon.com.br/ | haiku-5-5 | ok | 25.801 | sim | 0 | 39.669+5.389 | 0,010432 | 0,006661 | media | 0 | `saidas/2026-12-10/013619_amazon_com_br` |
| https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/decreto/d7962.htm | haiku-5-5 | ok | 1.994 | não | 1.994 | 4.590+2.544 | 0,002093 | 0,001831 | alta | 1 | `saidas/2026-12-10/013757_planalto_gov_br_ccivil_03_ato2011_2014_2013_decreto_d7962_ht` |
| https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html | haiku-5-5 | ok | 392 | não | 392 | 2.316+2.191 | 0,001382 | 0,001347 | baixa | 0 | `saidas/2026-12-10/013812_books_toscrape_com_catalogue_a_light_in_the_attic_1000_index` |
| https://www.python.org/privacy/ | haiku-5-5 | ok | 667 | não | 667 | 2.748+3.968 | 0,002370 | 0,002292 | media | 0 | `saidas/2026-12-10/013834_python_org_privacy` |
| https://books.toscrape.com/ | sonnet-5-5 | ok | 2.681 | sim | 0 | 5.685+655 | 0,029286 | 0,017920 | nenhuma | 0 | `saidas/2026-12-10/013852_books_toscrape_com` |
| https://www.gov.br/pt-br | sonnet-5-5 | ok | 5.402 | sim | 0 | 10.845+2.330 | 0,062647 | 0,044990 | media | 0 | `saidas/2026-12-10/013907_gov_br_pt_br` |
| https://www.amazon.com.br/ | sonnet-5-5 | ok | 25.801 | sim | 0 | 39.647+2.716 | 0,181715 | 0,106454 | media | 2 | `saidas/2026-12-10/013924_amazon_com_br` |

Resumo dos custos (só IA + Jina, US$):

| Grupo | Análises | Custo informado | Custo API sem cache | Por 1.000 páginas (API) |
|---|---|---|---|---|
| Haiku, 15 relatórios finais (sem a 1ª Wikipedia) | 15 | 0,0534 | 0,0369 | ~2,46 |
| Haiku, 1ª análise da Wikipedia (estimativa 2,0, faixa cara) | 1 | 0,1068 | 0,0563 | — |
| Sonnet, 3 páginas | 3 | 0,2736 | 0,1694 | ~56 |

## Problemas encontrados

1. **Wikipedia "Brasil" passou da faixa de 100 mil tokens do Haiku (corrigido, D-038).** Com a
   estimativa `caracteres / 2.0` da SISTEMA.md, o corte em 95 mil tokens estimados (190.000
   caracteres) deu **103.110 tokens reais** de prompt: a chamada inteira foi cobrada na faixa 5x
   mais cara (US$ 0,0563 via API sem cache). A proporção real medida nas 12 páginas foi de
   1,47 a 2,49 caracteres por token; páginas com muitos links ficam abaixo de 2,0 (Amazon 1,52;
   webscraper 1,47; Wikipedia 1,87). Com o novo padrão `LLM_CARACTERES_POR_TOKEN=1.5`, a
   reanálise ficou com **78.562 tokens** (28,9% da página analisada) e custou **US$ 0,0084**
   via API, 6,7x menos. **Pendente de confirmação do usuário.**
2. **Mercado Livre não sai nem com shadow DOM + browser (D-039).** A nova tentativa devolveu os
   mesmos 72 tokens (aviso de cookies + "Ocorreu um erro"). O Jina avisou que serviu um
   snapshot do próprio cache, e a `finalUrl` aponta para `/gz/account-verification` (bloqueio
   antirrobô). O relatório de falha explica o motivo e sugere abrir a página e enviar um print.
3. **Conferência de trechos rígida demais em 2 casos (corrigido, D-040).** (a) O Sonnet copiou
   literalmente um link markdown cortado ao meio (`Condições de Uso](https://...)`); (b) o texto
   do Decreto no Planalto tem palavras quebradas pelo próprio site ("I  I -", "ante  riores"), e a
   IA copiou a versão corrigida. A conferência agora aceita a cópia literal e a cópia sem
   espaços. Rechecando os relatórios da fase: 13 → 9 trechos não verificados. Os 9 que sobraram
   são reformatações reais da IA (link reescrito como "texto (url)", itens de lista unidos por
   ";", linha de tabela reescrita, frase resumida da Wikipedia) e **1 erro real de citação do
   Sonnet** na Amazon: na página está "De:R$4.799,90 **R$4.799,90** 16% off", e o Sonnet escreveu
   "De:R$4.799,90 **R$3.999,90** 16% off". A antialucinação funcionou como esperado.
4. **Raciocínio (thinking) do Haiku pelo CLI.** O Haiku gastou de 858 a 5.389 tokens de saída
   por página, metade ou mais em thinking (D-027). Pela API, sem thinking, a saída deve ser
   menor. O Sonnet gastou menos saída (655 a 2.716).
5. **Custo informado x API sem cache.** O Claude Code grava toda a entrada em cache de 1h (2x o
   preço de entrada), mas às vezes lê do cache (mesma página/prompt analisado minutos antes);
   por isso o "informado" fica ora acima, ora abaixo do "API sem cache". Para projetar o custo de
   produção, vale a coluna "API sem cache" (MEDICAO_DE_CUSTOS.md, seção 6).
6. **Rodapé mantido valeu a pena (D-005).** Na Amazon, os dois modelos acharam razão social,
   CNPJ (15.436.940/0001-03), endereço e e-mail, todos no rodapé.

## Comparação Haiku x Sonnet (mesmas 3 páginas, do cache)

| Página | Haiku: infos / pontos / custo API | Sonnet: infos / pontos / custo API | Sonnet/Haiku |
|---|---|---|---|
| books.toscrape.com | 4 / 1 / US$ 0,00142 | 2 / 1 / US$ 0,01792 | 12,6x |
| gov.br | 10 / 5 / US$ 0,00242 | 10 / 5 / US$ 0,04499 | 18,6x |
| amazon.com.br | 10 / 4 / US$ 0,00666 | 10 / 5 / US$ 0,10645 | 16,0x |

Leitura qualitativa (n=1, leitura dos relatórios em `saidas/`):

- **books.toscrape**: os dois perceberam que é um site de demonstração com preços fictícios e
  deram relevância "nenhuma". O Haiku listou mais itens (preço de exemplo, estoque); o Sonnet foi
  mais enxuto.
- **gov.br**: qualidade equivalente. Os dois leram a declaração de cookies e levantaram indícios
  de LGPD (consentimento, cookies de publicidade de terceiros num portal público, finalidade não
  informada). O Sonnet notou detalhes a mais (cookies de homologação na lista, duplicidades), mas
  pôs como "responsável" um nome que não é razão social ("Govbr (portal gov.br)").
- **amazon.com.br**: o Sonnet foi mais concreto (5 ofertas com produto, preço "De/Por" e %
  de desconto, além de citar o Decreto 7.962/2013) e o Haiku mais genérico nas ofertas, mas
  com todos os trechos verificados. O Sonnet errou um valor ao citar um trecho (ver problema 3).

**Conclusão:** manter o **Haiku como padrão** (D-009 confirmada). Ele custa 13 a 19x menos, com
qualidade suficiente para triagem. O Sonnet (`--modelo sonnet`) fica como opção para páginas de
relevância alta, em que vale ter ofertas e preços detalhados.

## Critérios de pronto da Fase 5

- [x] As 16 URLs têm pasta em `saidas/` (relatório ou falha explicada).
- [x] Nenhuma quebrou o processo.
- [x] Consumo do Jina na fase registrado (`DECISOES.md`, log de consumo) e abaixo de 100 mil: 3.125.
