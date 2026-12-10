# Fixtures do DJEN (dados fictícios)

Respostas **sintéticas** da API do DJEN (`GET /api/v1/comunicacao` e `/comunicacao/tribunal`),
com a **mesma estrutura** do retorno real conferido em 2026-12-10. Nomes de partes, advogados,
OABs, hashes e links são inventados. Os números de processo têm dígito verificador válido.

| Arquivo | Usado para testar |
|---|---|
| `comunicacoes_processo.example.json` | consulta por número de processo: 4 comunicações do processo `1234567-33.2026.8.05.0001` (TJBA): audiência com `&agrave;` (entidade HTML), intimação com prazo de 5 dias, uma **cancelada** (`ativo=false`), uma sentença com tags `<b>`/`<u>` e 2 advogados |
| `comunicacoes_oab.example.json` | consulta por OAB (99999/BA): 3 processos diferentes, de 2 tribunais (TJBA e TRT5), incluindo um **edital** (`meio=E`); a sentença do arquivo acima se repete aqui (deduplicação por `id`) |
| `comunicacoes_vazio.example.json` | consulta sem resultado (`count=0`) |
| `tribunais.example.json` | `/comunicacao/tribunal` reduzido (Nacional, BA e SP). Dado institucional real, sem dados pessoais |

Para simular paginação, os testes montam as páginas em memória a partir desses itens
(ex.: `count=250` e 3 respostas de 100, 100 e 50 itens), com `respx`.

## Regra

**Nunca** coloque respostas reais do DJEN ou do DataJud no git: elas trazem nomes de partes e
advogados, e o repositório é público. Amostras reais ficam em `data/amostras/` (ignorado pelo
git). Para criar uma fixture nova, copie a estrutura de uma amostra real e troque todos os nomes,
números de OAB, hashes, links e o número do processo por valores fictícios (gerar o dígito
verificador com `app/fontes/processo_cnj.py`).
