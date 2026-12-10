"""Fase 9 (SISTEMA_DJEN.md, seção 11): testes reais com o DJEN ao vivo e a IA pela assinatura.

Casos: 3 processos por número (das amostras), os mesmos 3 com Sonnet (comparação de modelos,
DJEN pelo cache), 1 consulta por parte com `meio=E`, 1 consulta sem resultado e, se `--oab` for
dado (o usuário escolhe a OAB), 1 consulta por OAB.

Tetos da fase: 60 requisições ao DJEN e 30 processos analisados pela IA (o script para antes).
Identificadores reais ficam só em `data/amostras/djen/<data>/fase9/` (fora do git); a versão
anonimizada (processo A, B, C...) vai para `experimentos/<data>-djen/metricas.json`.

    .venv/bin/python scripts/fase9_djen.py --casos processos,sonnet,parte,vazio
    .venv/bin/python scripts/fase9_djen.py --casos oab --oab 12345 BA [--max-processos 10]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import statistics
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.fluxos.djen import ResultadoFluxoDJEN, consultar  # noqa: E402
from app.fontes import processo_cnj  # noqa: E402
from app.fontes.djen.consulta import ConsultaDJEN, consulta_oab, consulta_parte, consulta_processo  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
AMOSTRA = RAIZ / "data" / "amostras" / "djen" / "2026-12-10"
PASTA_REAL = AMOSTRA / "fase9"
PASTA_EXP = RAIZ / "experimentos" / "2026-12-10-djen"
MAX_REQ_FASE = 60
MAX_PROC_FASE = 30
TIPOS_FALHA = ("id", "trecho", "data", "evento", "prazo", "cancelada", "ultimo_ato")


def _itens() -> list[dict[str, Any]]:
    its: list[dict[str, Any]] = []
    for f in sorted(AMOSTRA.glob("djen_amostra*.json")):
        its += json.loads(f.read_text(encoding="utf-8")).get("items", [])
    return its


def escolher_casos() -> dict[str, Any]:
    """Escolha determinística a partir das amostras: 3 processos (texto curto, médio e longo),
    1 parte de um edital e 1 número fictício com DV válido (sem resultado)."""
    its = sorted(_itens(), key=lambda i: (len(i["texto"]), i["id"]))
    vistos: list[dict[str, Any]] = []
    for alvo in (its[0], its[len(its) // 2], its[-1]):
        cand = next(i for i in ([alvo] + its) if i["numero_processo"] not in {v["numero_processo"] for v in vistos})
        vistos.append(cand)
    edital = next(i for i in _itens() if i["meio"] == "E" and any(len(d["nome"].split()) >= 2 for d in i["destinatarios"]))
    nome = next(d["nome"] for d in edital["destinatarios"] if len(d["nome"].split()) >= 2)
    pub = date.fromisoformat(edital["data_disponibilizacao"])
    seq, ano, j, tr, orig = "0000001", "2026", "8", "05", "9999"
    vazio = f"{seq}{processo_cnj.gerar_dv(seq, ano, j, tr, orig)}{ano}{j}{tr}{orig}"
    return {
        "processos": [v["numero_processo"] for v in vistos],
        "parte": {"nome": nome, "tribunal": edital["siglaTribunal"], "desde": (pub - timedelta(days=29)).isoformat(),
                  "ate": pub.isoformat()},
        "vazio": vazio,
    }


def requisicoes_djen_desde(inicio: str) -> int:
    db = config.get_settings().arquivo_usage_db
    with sqlite3.connect(db) as c:
        return int(c.execute("SELECT COUNT(*) FROM external_calls WHERE provider='djen' AND ts >= ? "
                             "AND COALESCE(feature,'') != 'djen_reconhecimento'", (inicio,)).fetchone()[0])


def metricas(rotulo: str, r: ResultadoFluxoDJEN, segundos: float, modelo: str | None) -> dict[str, Any]:
    m = r.metadados
    ia = m.get("ia") or {}
    pasta = Path(r.pasta)
    rels = [pasta / "relatorio.json"] if (pasta / "relatorio.json").exists() else sorted(pasta.glob("processos/*/relatorio.json"))
    falhas = {t: 0 for t in TIPOS_FALHA}
    por_processo = []
    for f in rels:
        rj = json.loads(f.read_text(encoding="utf-8"))
        for k, v in (rj.get("falhas_verificacao") or {}).items():
            falhas[k] = falhas.get(k, 0) + v
        meta_p = json.loads((f.parent / "metadados.json").read_text(encoding="utf-8"))
        iap = meta_p.get("ia") or {}
        rel = rj.get("relatorio") or {}
        itens = rel.get("comunicacoes") or []
        por_processo.append({
            "status": rj.get("status"), "comunicacoes_enviadas": (rj.get("preparacao") or {}).get("enviadas"),
            "itens": len(itens), "eventos": sum(1 for i in itens if i.get("evento_agendado")),
            "prazos": sum(1 for i in itens if i.get("prazo")),
            "prazos_sugeridos": sum(1 for i in itens if i.get("prazo_legal_sugerido")),
            "pontos": len(rel.get("pontos_de_atencao") or []), "tentativas": iap.get("tentativas"),
            "tokens_entrada": iap.get("tokens_entrada"), "tokens_saida": iap.get("tokens_saida"),
            "custo_informado_usd": iap.get("custo_informado_usd"),
            "custo_api_sem_cache_usd": iap.get("custo_api_sem_cache_usd"),
            "falhas": rj.get("falhas_verificacao"),
        })
    d = m.get("djen") or {}
    return {
        "caso": rotulo, "modelo": modelo or ia.get("modelo"), "status": r.status, "fluxo": r.fluxo,
        "comunicacoes": m.get("comunicacoes"), "processos": m.get("processos"),
        "processos_analisados": len(rels), "requisicoes_djen": d.get("requisicoes"), "djen_do_cache": d.get("do_cache"),
        "truncado": d.get("truncado"), "count_api": d.get("count"),
        "tokens_entrada": sum(p["tokens_entrada"] or 0 for p in por_processo),
        "tokens_saida": sum(p["tokens_saida"] or 0 for p in por_processo),
        "custo_informado_usd": m.get("custo_total_usd"),
        "custo_api_sem_cache_usd": sum(p["custo_api_sem_cache_usd"] or 0 for p in por_processo),
        "falhas_verificacao": falhas, "tempo_s": round(segundos, 1), "por_processo": por_processo,
        "pasta": r.pasta,
    }


async def rodar(rotulo: str, c: ConsultaDJEN, *, modelo: str | None = None, max_processos: int | None = None,
                ja_analisados: int = 0) -> dict[str, Any]:
    t0 = time.monotonic()
    restante = MAX_PROC_FASE - ja_analisados
    if restante <= 0:
        raise SystemExit("teto de 30 processos analisados pela IA atingido")
    lim = min(max_processos or restante, restante)
    r = await consultar(c, modelo=modelo, max_processos=lim)
    m = metricas(rotulo, r, time.monotonic() - t0, modelo)
    print(f"[{rotulo}] {m['status']} | {m['comunicacoes']} comunicações, {m['processos']} processo(s), "
          f"{m['processos_analisados']} analisado(s) | DJEN {m['requisicoes_djen']} req{' (cache)' if m['djen_do_cache'] else ''} | "
          f"IA {m['modelo']} {m['tokens_entrada']}+{m['tokens_saida']} tokens | custo {m['custo_informado_usd']:.6f} "
          f"(API s/ cache {m['custo_api_sem_cache_usd']:.6f}) | falhas {sum(m['falhas_verificacao'].values())} | {m['tempo_s']} s",
          flush=True)
    return m


def _salvar(resultados: list[dict[str, Any]], casos: dict[str, Any]) -> None:
    PASTA_REAL.mkdir(parents=True, exist_ok=True)
    (PASTA_REAL / "casos.json").write_text(json.dumps(casos, ensure_ascii=False, indent=1), encoding="utf-8")
    (PASTA_REAL / "resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    PASTA_EXP.mkdir(parents=True, exist_ok=True)
    anon = [{k: v for k, v in x.items() if k != "pasta"} for x in resultados]
    (PASTA_EXP / "metricas.json").write_text(json.dumps(anon, ensure_ascii=False, indent=1), encoding="utf-8")


async def main(casos_pedidos: list[str], oab: list[str] | None, max_proc_oab: int | None) -> int:
    inicio = (datetime.now(UTC) - timedelta(seconds=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
    anteriores = json.loads((PASTA_REAL / "resultados.json").read_text()) if (PASTA_REAL / "resultados.json").exists() else []
    casos = escolher_casos()
    resultados = [x for x in anteriores if x["caso"].split(":")[0] not in casos_pedidos]
    analisados = sum(x["processos_analisados"] for x in resultados)
    req_antes = sum(x["requisicoes_djen"] or 0 for x in resultados)
    rotulos = "ABC"

    def guarda() -> None:
        total = req_antes + requisicoes_djen_desde(inicio)
        if total >= MAX_REQ_FASE:
            raise SystemExit(f"teto de {MAX_REQ_FASE} requisições ao DJEN atingido ({total})")

    if "processos" in casos_pedidos:
        for k, n in enumerate(casos["processos"]):
            guarda()
            m = await rodar(f"processos:{rotulos[k]}:haiku", consulta_processo(n), modelo="haiku", ja_analisados=analisados)
            analisados += m["processos_analisados"]
            resultados.append(m)
            _salvar(resultados, casos)
    if "sonnet" in casos_pedidos:
        for k, n in enumerate(casos["processos"]):
            guarda()
            m = await rodar(f"sonnet:{rotulos[k]}:sonnet", consulta_processo(n), modelo="sonnet", ja_analisados=analisados)
            analisados += m["processos_analisados"]
            resultados.append(m)
            _salvar(resultados, casos)
    if "parte" in casos_pedidos:
        guarda()
        p = casos["parte"]
        m = await rodar("parte:edital", consulta_parte(p["nome"], p["tribunal"], p["desde"], p["ate"], meio="E"),
                        max_processos=5, ja_analisados=analisados)
        analisados += m["processos_analisados"]
        resultados.append(m)
        _salvar(resultados, casos)
    if "vazio" in casos_pedidos:
        guarda()
        m = await rodar("vazio:processo_inexistente", consulta_processo(casos["vazio"]), ja_analisados=analisados)
        resultados.append(m)
        _salvar(resultados, casos)
    if "oab" in casos_pedidos:
        if not oab:
            raise SystemExit("o caso oab exige --oab NUMERO UF (a OAB é escolhida pelo usuário)")
        guarda()
        m = await rodar("oab:usuario", consulta_oab(oab[0], oab[1]), max_processos=max_proc_oab, ja_analisados=analisados)
        analisados += m["processos_analisados"]
        resultados.append(m)
        _salvar(resultados, casos)

    req = sum(x["requisicoes_djen"] or 0 for x in resultados)
    custos = [p["custo_informado_usd"] for x in resultados for p in x["por_processo"] if p["custo_informado_usd"]]
    print(f"\nTotal da fase: {req} requisições ao DJEN (teto {MAX_REQ_FASE}), {analisados} processos analisados "
          f"(teto {MAX_PROC_FASE}).")
    if custos:
        print(f"Custo por processo: mín {min(custos):.6f} | mediana {statistics.median(custos):.6f} | máx {max(custos):.6f}")
    print(f"Métricas anonimizadas: {PASTA_EXP / 'metricas.json'} | completas (fora do git): {PASTA_REAL}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--casos", default="processos,sonnet,parte,vazio")
    ap.add_argument("--oab", nargs=2, metavar=("NUMERO", "UF"), default=None)
    ap.add_argument("--max-processos", type=int, default=None, help="limite do caso oab")
    a = ap.parse_args()
    sys.exit(asyncio.run(main([x.strip() for x in a.casos.split(",") if x.strip()], a.oab, a.max_processos)))
