#!/usr/bin/env python3
"""Etapa 1: extrai páginas com o Jina Reader e registra o consumo de tokens.

Usa JINA_API_KEY do ambiente (ou de ../../.env) se existir; sem chave funciona
com limite de 20 req/min. A contagem de tokens é a mesma nos dois casos.
"""
import json, os, time, urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
PAGINAS = {
    "wikipedia_cdc": "https://pt.wikipedia.org/wiki/C%C3%B3digo_de_Defesa_do_Consumidor",
    "lei_14181_superendividamento": "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14181.htm",
    "planalto_cdc_compilado": "https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm",
}


def chave_jina():
    if os.environ.get("JINA_API_KEY"):
        return os.environ["JINA_API_KEY"]
    env = AQUI.parent.parent / ".env"
    if env.exists():
        for linha in env.read_text().splitlines():
            if linha.startswith("JINA_API_KEY="):
                return linha.split("=", 1)[1].strip().strip('"')
    return None


def extrair(url, chave):
    req = urllib.request.Request("https://r.jina.ai/" + url, headers={"Accept": "application/json"})
    if chave:
        req.add_header("Authorization", f"Bearer {chave}")
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=120) as r:
        corpo = json.load(r)
        header_tokens = r.headers.get("x-usage-tokens")
    return corpo, header_tokens, int((time.monotonic() - t0) * 1000)


def main():
    chave = chave_jina()
    print("JINA_API_KEY:", "definida" if chave else "ausente (modo sem chave, 20 req/min)")
    (AQUI / "paginas").mkdir(exist_ok=True)
    resultados = []
    for nome, url in PAGINAS.items():
        corpo, header_tokens, ms = extrair(url, chave)
        d = corpo["data"]
        (AQUI / "paginas" / f"{nome}.md").write_text(d["content"])
        r = {
            "pagina": nome, "url": url, "titulo": d.get("title"),
            "caracteres": len(d["content"]),
            "jina_tokens": d["usage"]["tokens"],
            "jina_header_x_usage_tokens": int(header_tokens) if header_tokens else None,
            "jina_usage": d["usage"], "latencia_ms": ms, "com_chave": bool(chave),
        }
        resultados.append(r)
        print(f'{nome:<32} {r["caracteres"]:>7} chars  {r["jina_tokens"]:>6} tokens Jina  {ms} ms')
    (AQUI / "jina_resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
