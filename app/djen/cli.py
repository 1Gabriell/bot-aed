"""Comandos `djen` do CLI (SISTEMA_DJEN.md, seção 8)."""
from __future__ import annotations

import argparse
import asyncio

from app.djen.cliente import ErroDJEN
from app.djen.dependencias import cliente_djen
from app.djen.fluxo import ResultadoFluxoDJEN, consultar
from app.nucleo.formato import fmt_int
from app.djen.consulta import (
    ConsultaDJEN,
    ConsultaInvalida,
    consulta_livre,
    consulta_oab,
    consulta_parte,
    consulta_processo,
)
from app.djen.processo_cnj import ProcessoInvalido
from app.nucleo.formato import usd
from app.nucleo.ia.modelos import ErroConfigModelos
from app.nucleo.usage.pricing import ModeloDesconhecido

EXEMPLOS = """Combinações úteis:
  o que saiu para mim esta semana:      djen oab 99999 BA                (padrão: últimos 7 dias)
  o que saiu no processo X:             djen processo 1234567-33.2026.8.05.0001
  ... desde a última vez:               djen processo <numero> --desde 2026-12-01
  editais contra a parte Y em novembro: djen parte "NOME COMPLETO" --tribunal TJBA --desde 2026-11-01 --ate 2026-11-30 --meio E
  OAB só no TRT5:                       djen oab 99999 BA --tribunal TRT5
  investigar filtros da API:            djen consultar --filtro siglaTribunal=TJBA --filtro texto=penhora ...
"""


COMANDOS = ("djen",)


def configurar(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    d = sub.add_parser("djen", help="comunicações do DJEN (Diário de Justiça Eletrônico Nacional)",
                       description="Consulta a API pública do DJEN.", epilog=EXEMPLOS,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    ds = d.add_subparsers(dest="djen_comando", required=True)

    def comuns(p: argparse.ArgumentParser, datas: bool = True) -> None:
        if datas:
            p.add_argument("--desde", default=None, help="AAAA-MM-DD")
            p.add_argument("--ate", default=None, help="AAAA-MM-DD")
        p.add_argument("--modelo", default=None, help="haiku | sonnet | opus | id completo (padrão: config/modelos.yaml)")
        p.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
        p.add_argument("--sem-ia", action="store_true", help="só busca e organiza, sem interpretação")
        p.add_argument("--sem-cache", action="store_true", help="ignora o cache local do DJEN")

    p = ds.add_parser("processo", help="comunicações de um processo (número CNJ, com ou sem máscara)")
    p.add_argument("numero")
    p.add_argument("--meio", choices=["D", "E"], default=None)
    comuns(p)

    o = ds.add_parser("oab", help="comunicações para uma OAB (padrão: últimos 7 dias)")
    o.add_argument("numero")
    o.add_argument("uf")
    o.add_argument("--tribunal", default=None, help="sigla, ex.: TJBA, TRT5")
    o.add_argument("--meio", choices=["D", "E"], default=None)
    o.add_argument("--max-processos", type=int, default=None,
                   help="máximo de processos analisados pela IA (padrão: DJEN_MAX_PROCESSOS_POR_CONSULTA)")
    comuns(o)

    pa = ds.add_parser("parte", help="comunicações com o nome de uma parte (exige tribunal e período)")
    pa.add_argument("nome")
    pa.add_argument("--tribunal", required=True)
    pa.add_argument("--meio", choices=["D", "E"], default=None)
    pa.add_argument("--max-processos", type=int, default=None)
    comuns(pa)

    c = ds.add_parser("consultar", help="consulta livre com parâmetros da API (sem IA)")
    c.add_argument("--filtro", action="append", default=[], metavar="chave=valor")
    c.add_argument("--com-ia", action="store_true", help="interpreta cada processo com a IA")
    c.add_argument("--modelo", default=None)
    c.add_argument("--backend", choices=["claude_cli", "anthropic_api"], default=None)
    c.add_argument("--max-processos", type=int, default=None)
    c.add_argument("--sem-cache", action="store_true")

    t = ds.add_parser("tribunais", help="tribunais no DJEN e data do último envio")
    t.add_argument("--uf", default=None, help="só uma UF (ex.: BA); 'NAC' para os nacionais")
    t.add_argument("--sem-cache", action="store_true")


def _consulta(args: argparse.Namespace) -> ConsultaDJEN:
    cmd = args.djen_comando
    if cmd == "processo":
        return consulta_processo(args.numero, desde=args.desde, ate=args.ate, meio=args.meio)
    if cmd == "oab":
        return consulta_oab(args.numero, args.uf, desde=args.desde, ate=args.ate, sigla_tribunal=args.tribunal,
                            meio=args.meio)
    if cmd == "parte":
        return consulta_parte(args.nome, args.tribunal, args.desde, args.ate, meio=args.meio)
    filtros: dict[str, str] = {}
    for f in args.filtro:
        chave, sep, valor = f.partition("=")
        if not sep or not chave.strip():
            raise ConsultaInvalida(f"filtro deve ser chave=valor: {f!r}")
        filtros[chave.strip()] = valor.strip()
    return consulta_livre(filtros)


def _resumo(r: ResultadoFluxoDJEN) -> str:
    d = r.metadados["djen"]
    if r.status == "erro_fonte":
        return f"[erro_fonte] {d.get('erro')}\n  pasta: {r.pasta}"
    ia = r.metadados.get("ia") or {}
    origem = "cache" if d.get("do_cache") else f"{fmt_int(d.get('requisicoes'))} requisição(ões)"
    linhas = [f"[{r.status}] {r.metadados['consulta']} | {fmt_int(r.metadados['comunicacoes'])} comunicações em "
              f"{fmt_int(r.metadados['processos'])} processo(s) | API informou {fmt_int(d.get('count'))} | DJEN: {origem}"]
    if ia.get("chamada"):
        linhas[0] += (f" | IA {ia.get('modelo')}: {fmt_int(ia.get('processos_analisados'))} processo(s), "
                      f"total {usd(r.custo_total_usd)}")
    for aviso in d.get("avisos") or []:
        linhas.append(f"  aviso: {aviso}")
    for p in r.processos[:20]:
        st = f" [{p['status']}]" if "status" in p else ""
        custo = f" {usd(p['custo_usd'])}" if p.get("custo_usd") is not None else ""
        linhas.append(f"  - {p['numero']} {p['tribunal'] or ''}{st}: {p['comunicacoes']} comunicação(ões), "
                      f"última em {p['ultima_data']} ({p['ultimo_documento']}){custo}")
    if len(r.processos) > 20:
        linhas.append(f"  ... e mais {len(r.processos) - 20} processo(s) (ver resumo.md)")
    linhas.append(f"  pasta: {r.pasta}")
    return "\n".join(linhas)


def _tribunais(uf: str | None, sem_cache: bool) -> int:
    dados, do_cache = asyncio.run(cliente_djen().tribunais(sem_cache=sem_cache))
    print("Tribunais no DJEN" + (" (do cache)" if do_cache else ""))
    for grupo in dados:
        sigla_uf = grupo.get("uf") or "NAC"
        if uf and sigla_uf.upper() != uf.upper():
            continue
        print(f"{sigla_uf} — {grupo.get('nomeEstado')}")
        for i in grupo.get("instituicoes") or []:
            print(f"   {i.get('sigla', ''):<8} último envio: {i.get('dataUltimoEnvio') or '-':<12} {i.get('nome', '')}")
    return 0


def executar(args: argparse.Namespace) -> int:
    try:
        if args.djen_comando == "tribunais":
            return _tribunais(args.uf, args.sem_cache)
        consulta = _consulta(args)
    except (ConsultaInvalida, ProcessoInvalido) as e:
        print(f"Consulta recusada: {e}")
        return 2
    except ErroDJEN as e:
        print(f"Erro ao consultar o DJEN: {e}")
        return 1
    sem_ia = (not args.com_ia) if args.djen_comando == "consultar" else args.sem_ia
    try:
        r = asyncio.run(consultar(consulta, sem_ia=sem_ia, sem_cache=args.sem_cache, modelo=getattr(args, "modelo", None),
                                  backend=getattr(args, "backend", None),
                                  max_processos=getattr(args, "max_processos", None)))
    except (ModeloDesconhecido, ErroConfigModelos) as e:
        print(f"Modelo de IA inválido: {e}")
        return 2
    print(_resumo(r))
    return 0 if r.status in ("ok", "vazio") else 1
