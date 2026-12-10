"""Reconhecimento ao vivo da API do DJEN (SISTEMA_DJEN.md, Fase 7). No máximo 13 requisições.

Responde às 7 perguntas da Fase 7 usando um item das amostras reais de `data/amostras/djen/`.
Todas as chamadas passam por `app/djen/cliente.py` (ritmo, registro em `external_calls`).
As respostas completas (com nomes) ficam só em `data/amostras/djen/<data>/reconhecimento/`
(fora do git). Na tela e no `resumo.json` aparecem só contagens e respostas sim/não.

    .venv/bin/python scripts/reconhecer_djen.py [--amostra data/amostras/djen/2026-12-10]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import unicodedata
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.djen.cliente import ClienteDJEN, ErroDJEN  # noqa: E402
from app.djen.dependencias import cliente_djen  # noqa: E402
from app.nucleo import config  # noqa: E402
from app.nucleo.usage import context  # noqa: E402

MAX_REQUISICOES = 13


def sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))


def escolher_item(pasta: Path) -> dict[str, Any]:
    """Item com parte de 3+ palavras (de preferência com acento), advogado com OAB e texto."""
    itens = []
    for f in sorted(pasta.glob("djen_amostra*.json")):
        itens += json.loads(f.read_text(encoding="utf-8")).get("items", [])

    def nota(it: dict[str, Any]) -> tuple[int, int, int]:
        partes = [d["nome"] for d in it.get("destinatarios") or [] if len((d.get("nome") or "").split()) >= 3]
        advs = [a for a in it.get("destinatarioadvogados") or []
                if (a.get("advogado") or {}).get("numero_oab") and len(((a.get("advogado") or {}).get("nome") or "").split()) >= 3]
        acento = any(sem_acento(n) != n for n in partes)
        return (bool(partes) and bool(advs), acento, -len(it.get("texto") or ""))

    return max(itens, key=nota)


class Reconhecimento:
    def __init__(self, cli: ClienteDJEN, pasta_saida: Path) -> None:
        self.cli = cli
        self.pasta = pasta_saida
        self.n = 0
        self.limites: set[str] = set()

    async def get(self, rotulo: str, params: dict[str, str]) -> dict[str, Any]:
        if self.cli.requisicoes >= MAX_REQUISICOES:
            raise SystemExit(f"teto de {MAX_REQUISICOES} requisições atingido; parando")
        self.n += 1
        p = {"itensPorPagina": "100", "pagina": "1", **params}
        alvo = "djen:reconhecimento:" + hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()[:12]
        try:
            r = await self.cli.requisitar("/comunicacao", p, alvo)
            res = {"status": r.status, "dados": r.dados, "headers": r.headers}
        except ErroDJEN as e:
            res = {"status": None, "erro": str(e), "dados": None, "headers": {}}
        if res["headers"].get("x-ratelimit-limit"):
            self.limites.add(res["headers"]["x-ratelimit-limit"])
        (self.pasta / f"{self.n:02d}_{rotulo}.json").write_text(
            json.dumps({"params": p, **res}, ensure_ascii=False, indent=1), encoding="utf-8")
        return res


def resumo_resposta(res: dict[str, Any], item_id: int) -> dict[str, Any]:
    d = res.get("dados")
    itens = d.get("items") if isinstance(d, dict) and isinstance(d.get("items"), list) else None
    return {
        "http": res.get("status"),
        "count": d.get("count") if isinstance(d, dict) else None,
        "itens": len(itens) if itens is not None else None,
        "contem_o_item": any(int(i.get("id", -1)) == item_id for i in itens) if itens else False,
        "mensagem": (d.get("message") if isinstance(d, dict) else None) if res.get("status") != 200 else None,
        "erro": res.get("erro"),
    }


async def main(amostra: Path) -> int:
    s = config.get_settings()
    item = escolher_item(amostra)
    item_id = int(item["id"])
    data_pub = date.fromisoformat(item["data_disponibilizacao"])
    trib = item["siglaTribunal"]
    parte = next(d["nome"] for d in item["destinatarios"] if len(d["nome"].split()) >= 3)
    adv = next(a["advogado"] for a in item["destinatarioadvogados"]
               if a["advogado"].get("numero_oab") and len(a["advogado"]["nome"].split()) >= 3)
    palavras = [w for w in sem_acento(item.get("texto") or "").split() if w.isalpha() and len(w) >= 9]
    palavra = max(palavras, key=len) if palavras else "intimacao"
    dia = data_pub.isoformat()

    saida = amostra / "reconhecimento"
    saida.mkdir(parents=True, exist_ok=True)
    cli = cliente_djen()
    rec = Reconhecimento(cli, saida)
    R: dict[str, Any] = {}
    base_dia = {"siglaTribunal": trib, "dataDisponibilizacaoInicio": dia, "dataDisponibilizacaoFim": dia}

    async with context.trace(feature="djen_reconhecimento") as tr, context.subagent("fonte_djen"):
        # 1. nomeParte: exato, parcial (2 primeiras palavras), minúsculas sem acento
        for rot, nome in (("parte_exato", parte), ("parte_parcial", " ".join(parte.split()[:2])),
                          ("parte_minusc_sem_acento", sem_acento(parte).lower())):
            R[rot] = resumo_resposta(await rec.get(rot, {**base_dia, "nomeParte": nome}), item_id)
        # 2. nomeAdvogado: idem
        for rot, nome in (("advogado_exato", adv["nome"]), ("advogado_parcial", " ".join(adv["nome"].split()[:2])),
                          ("advogado_minusc_sem_acento", sem_acento(adv["nome"]).lower())):
            R[rot] = resumo_resposta(await rec.get(rot, {**base_dia, "nomeAdvogado": nome}), item_id)
        # 3. intervalo de 30 e 90 dias com siglaTribunal + numeroOab
        oab = {"siglaTribunal": trib, "numeroOab": str(adv["numero_oab"]), "ufOab": str(adv["uf_oab"])}
        for dias in (30, 90):
            ini = (data_pub - timedelta(days=dias - 1)).isoformat()
            R[f"oab_{dias}_dias"] = resumo_resposta(await rec.get(f"oab_{dias}_dias", {
                **oab, "dataDisponibilizacaoInicio": ini, "dataDisponibilizacaoFim": dia}), item_id)
        # 4. numeroProcesso + intervalo (com o dia da publicação e sem ele)
        proc = {"numeroProcesso": item["numero_processo"]}
        R["processo_com_intervalo_do_dia"] = resumo_resposta(await rec.get("processo_intervalo_dia", {
            **proc, "dataDisponibilizacaoInicio": dia, "dataDisponibilizacaoFim": dia}), item_id)
        antes = (data_pub - timedelta(days=1)).isoformat()
        R["processo_com_intervalo_anterior"] = resumo_resposta(await rec.get("processo_intervalo_anterior", {
            **proc, "dataDisponibilizacaoInicio": (data_pub - timedelta(days=30)).isoformat(),
            "dataDisponibilizacaoFim": antes}), item_id)
        # 5. texto + numeroOab (no dia da publicação), comparado com a OAB sozinha no mesmo dia
        oab_dia = {**oab, "dataDisponibilizacaoInicio": dia, "dataDisponibilizacaoFim": dia}
        R["oab_dia_sem_texto"] = resumo_resposta(await rec.get("oab_dia_sem_texto", oab_dia), item_id)
        R["oab_dia_com_texto_do_item"] = resumo_resposta(await rec.get("oab_dia_com_texto",
                                                                       {**oab_dia, "texto": palavra}), item_id)
        # 6. página além do fim
        res = await rec.get("pagina_alem_do_fim", {**proc, "pagina": "50"})
        R["pagina_50_do_processo"] = resumo_resposta(res, item_id)
        trace_id = tr.trace_id

    resumo = {
        "executado_em": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "requisicoes": cli.requisicoes,
        "x_ratelimit_limit": sorted(rec.limites),
        "trace_id": trace_id,
        "base": {"tribunal": trib, "data_publicacao": dia, "parte_palavras": len(parte.split()),
                 "parte_tem_acento": sem_acento(parte) != parte,
                 "advogado_tem_acento": sem_acento(adv["nome"]) != adv["nome"]},
        "resultados": R,
    }
    (saida / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=1))
    print(f"\nRespostas completas (com nomes, fora do git): {saida}")
    print(f"DJEN_BASE_URL: {s.djen_base_url} | requisições feitas: {cli.requisicoes} (teto {MAX_REQUISICOES})")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--amostra", default="data/amostras/djen/2026-12-10")
    a = ap.parse_args()
    sys.exit(asyncio.run(main(Path(a.amostra))))
