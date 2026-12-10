"""Normalização das comunicações do DJEN (SISTEMA_DJEN.md, seção 5.4).

HTML do `texto` -> texto limpo; item bruto -> `Comunicacao`; deduplicação por `id`; ordenação
por data; agrupamento por processo. Comunicações canceladas continuam no grupo, marcadas.
"""
from __future__ import annotations

import html
import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from app.fontes import processo_cnj
from app.fontes.djen.modelos import Advogado, Comunicacao, Parte, ProcessoDJEN

_RE_QUEBRA = re.compile(r"<\s*br\s*/?\s*>|<\s*/?\s*p(?:\s[^>]*)?>|<\s*/\s*div\s*>", re.I)
_RE_TAG = re.compile(r"<[^>]+>")
_RE_ESP_LINHA = re.compile(r"[ \t\f\v ]+")
_RE_LINHAS_VAZIAS = re.compile(r"\n\s*\n+")


def limpar_texto(bruto: str | None) -> str:
    """Tags tratadas antes do `unescape` (D-050): `<br>`, `<p>`, `</div>` viram quebra de linha,
    as demais somem; depois as entidades; espaços colapsados, parágrafos mantidos."""
    t = bruto or ""
    t = _RE_QUEBRA.sub("\n", t)
    t = _RE_TAG.sub("", t)
    t = html.unescape(t).replace("\r\n", "\n").replace("\r", "\n")
    linhas = [_RE_ESP_LINHA.sub(" ", linha).strip() for linha in t.split("\n")]
    t = "\n".join(linhas)
    t = _RE_LINHAS_VAZIAS.sub("\n\n", t)
    return t.strip()


def url_certidao(base_url: str, hash_: str | None) -> str | None:
    return f"{base_url.rstrip('/')}/comunicacao/{hash_}/certidao" if hash_ else None


def _data(item: dict[str, Any]) -> date:
    v = item.get("data_disponibilizacao")
    if v:
        return date.fromisoformat(str(v)[:10])
    d, m, a = str(item["datadisponibilizacao"]).split("/")  # formato alternativo DD/MM/AAAA
    return date(int(a), int(m), int(d))


def comunicacao(item: dict[str, Any], base_url: str) -> Comunicacao:
    numero = processo_cnj.limpar(str(item.get("numero_processo") or item.get("numeroprocessocommascara") or ""))
    partes = [Parte(nome=str(d["nome"]).strip(), polo=d.get("polo")) for d in item.get("destinatarios") or [] if d.get("nome")]
    advogados = []
    for da in item.get("destinatarioadvogados") or []:
        a = da.get("advogado") or {}
        if a.get("nome"):
            advogados.append(Advogado(nome=str(a["nome"]).strip(), oab=a.get("numero_oab"), uf=a.get("uf_oab")))
    bruto = str(item.get("texto") or "")
    return Comunicacao(
        id=int(item["id"]), hash=item.get("hash"), data_disponibilizacao=_data(item),
        tribunal=item.get("siglaTribunal"), orgao=item.get("nomeOrgao"), tipo_comunicacao=item.get("tipoComunicacao"),
        tipo_documento=item.get("tipoDocumento"), classe=item.get("nomeClasse"), numero_processo=numero,
        numero_formatado=processo_cnj.formatar(numero), meio=item.get("meio"), link=item.get("link"),
        url_certidao=url_certidao(base_url, item.get("hash")),
        ativa=bool(item.get("ativo", True)) and not item.get("data_cancelamento"),
        motivo_cancelamento=item.get("motivo_cancelamento"), data_cancelamento=item.get("data_cancelamento"),
        partes=partes, advogados=advogados, texto=limpar_texto(bruto), texto_bruto=bruto,
    )


def normalizar_itens(itens: Iterable[dict[str, Any]], base_url: str) -> list[Comunicacao]:
    """Converte, deduplica por `id` (fica a primeira) e ordena por data e id (mais antiga primeiro)."""
    vistos: dict[int, Comunicacao] = {}
    for item in itens:
        c = comunicacao(item, base_url)
        vistos.setdefault(c.id, c)
    return sorted(vistos.values(), key=lambda c: (c.data_disponibilizacao, c.id))


def _unicos[T: (Parte, Advogado)](itens: Iterable[T]) -> list[T]:
    vistos: dict[tuple, T] = {}
    for i in itens:
        vistos.setdefault(tuple(i.model_dump().values()), i)
    return list(vistos.values())


def agrupar_por_processo(comunicacoes: list[Comunicacao]) -> list[ProcessoDJEN]:
    """Um `ProcessoDJEN` por número. Ordem: processo com comunicação mais recente primeiro."""
    grupos: dict[str, list[Comunicacao]] = {}
    for c in comunicacoes:
        grupos.setdefault(c.numero_processo, []).append(c)
    processos = []
    for numero, cs in grupos.items():
        cs = sorted(cs, key=lambda c: (c.data_disponibilizacao, c.id))
        ref = cs[-1]
        processos.append(ProcessoDJEN(
            numero=numero, numero_formatado=ref.numero_formatado,
            tribunal=ref.tribunal or processo_cnj.tribunal(numero), orgao=ref.orgao, classe=ref.classe,
            comunicacoes=cs, partes=_unicos(p for c in cs for p in c.partes),
            advogados=_unicos(a for c in cs for a in c.advogados),
        ))
    return sorted(processos, key=lambda p: (p.ultima_data or date.min, p.numero), reverse=True)


__all__ = ["agrupar_por_processo", "comunicacao", "limpar_texto", "normalizar_itens", "url_certidao"]
