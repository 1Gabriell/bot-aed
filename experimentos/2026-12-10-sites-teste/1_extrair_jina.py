#!/usr/bin/env python3
"""Etapa 1: extrai a lista de sites de teste com o Jina Reader (com chave).

Grava paginas/<slug>.md, raw/<slug>.json e jina_resultados.json.
"""
import json, os, re, time, urllib.error, urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
RAIZ = AQUI.parent.parent

SITES = [
    "https://example.com",
    "https://books.toscrape.com",
    "https://quotes.toscrape.com",
    "https://www.scrapethissite.com/pages/simple/",
    "https://quotes.toscrape.com/js/",
    "https://webscraper.io/test-sites/e-commerce/allinone",
    "https://webscraper.io/test-sites/e-commerce/ajax",
    "https://pt.wikipedia.org/wiki/Brasil",
    "https://www.gov.br/pt-br",
    "https://www.ibge.gov.br",
    "https://www.python.org/about/",
    "https://www.mercadolivre.com.br",
    "https://www.amazon.com.br",
]


def chave():
    if os.environ.get("JINA_API_KEY"):
        return os.environ["JINA_API_KEY"]
    for linha in (RAIZ / ".env").read_text().splitlines():
        if linha.startswith("JINA_API_KEY="):
            return linha.split("=", 1)[1].strip()
    raise SystemExit("JINA_API_KEY não encontrada no ambiente nem em .env")


def slug(url):
    s = re.sub(r"^https?://(www\.)?", "", url).strip("/")
    return re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()


def extrair(url, key):
    req = urllib.request.Request(
        "https://r.jina.ai/" + url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {key}"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, json.load(r), r.headers.get("x-usage-tokens"), int((time.monotonic() - t0) * 1000), None
    except urllib.error.HTTPError as e:
        corpo = e.read().decode(errors="replace")
        return e.code, None, e.headers.get("x-usage-tokens"), int((time.monotonic() - t0) * 1000), corpo[:500]
    except Exception as e:  # timeout, rede
        return None, None, None, int((time.monotonic() - t0) * 1000), repr(e)


def main():
    key = chave()
    for d in ("paginas", "raw"):
        (AQUI / d).mkdir(exist_ok=True)
    resultados = []
    for url in SITES:
        s = slug(url)
        status, corpo, header_tokens, ms, erro = extrair(url, key)
        d = (corpo or {}).get("data") or {}
        conteudo = d.get("content") or ""
        if corpo:
            (AQUI / "raw" / f"{s}.json").write_text(json.dumps(corpo, ensure_ascii=False, indent=2))
            (AQUI / "paginas" / f"{s}.md").write_text(conteudo)
        r = {
            "slug": s, "url": url, "jina_http": status, "erro": erro,
            "titulo": d.get("title"),
            "http_site": d.get("httpStatus") or (d.get("metadata") or {}).get("httpStatus"),
            "aviso": d.get("warning"),
            "caracteres": len(conteudo),
            "jina_tokens": ((d.get("usage") or {}).get("tokens")),
            "jina_header_tokens": int(header_tokens) if header_tokens else None,
            "latencia_ms": ms,
        }
        resultados.append(r)
        print(f'{s:<45} http={status} site={r["http_site"]} tokens={r["jina_tokens"]} '
              f'chars={r["caracteres"]} {ms}ms aviso={(r["aviso"] or "")[:80]} erro={(erro or "")[:120]}', flush=True)
    (AQUI / "jina_resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
