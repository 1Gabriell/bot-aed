"""D-055: o projeto é separado em núcleo, web e djen, com dependências num só sentido."""
from __future__ import annotations

import ast
import importlib.util

import pytest
from fastapi.testclient import TestClient

from app.nucleo.config import RAIZ

APP = RAIZ / "app"


def _imports(parte: str) -> dict[str, set[str]]:
    """Módulos `app.*` importados por cada arquivo de `app/<parte>/`."""
    out: dict[str, set[str]] = {}
    for p in (APP / parte).rglob("*.py"):
        mods: set[str] = set()
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                mods.add(n.module)
                mods.update(f"{n.module}.{a.name}" for a in n.names)
            elif isinstance(n, ast.Import):
                mods.update(a.name for a in n.names)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("app."):
                mods.add(n.value)  # import dinâmico por nome
        out[str(p.relative_to(RAIZ))] = {m for m in mods if m == "app" or m.startswith("app.")}
    return out


@pytest.mark.parametrize("parte, proibidas", [
    ("nucleo", ("app.web", "app.djen")),
    ("web", ("app.djen",)),
    ("djen", ("app.web",)),
])
def test_dependencias_num_so_sentido(parte, proibidas):
    violacoes = {arq: sorted(m for m in mods if m.startswith(proibidas))
                 for arq, mods in _imports(parte).items()}
    assert not {k: v for k, v in violacoes.items() if v}


def test_raiz_de_app_so_tem_pontos_de_entrada():
    soltos = sorted(p.name for p in APP.glob("*.py"))
    assert soltos == ["__init__.py", "__main__.py", "api.py"]
    pastas = {p.name for p in APP.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert "nucleo" in pastas and pastas <= {"djen", "nucleo", "web"}


def _exige(partes: str) -> None:
    for p in partes.split(","):
        if importlib.util.find_spec(f"app.{p}") is None:
            pytest.skip(f"parte {p} ausente")


@pytest.mark.parametrize("antigo", ["app.pipeline", "app.ia", "app.fontes", "app.fluxos", "app.saida", "app.usage",
                                    "app.extracao", "app.config", "app.dependencias", "app.cli", "app.cli_djen"])
def test_caminhos_antigos_nao_existem(antigo):
    assert importlib.util.find_spec(antigo) is None


def test_um_so_ponto_de_saida_por_api():
    # Jina, DJEN e IA: cada um só no seu arquivo (CLAUDE.md), agora com os caminhos de D-055
    pontos = {"r.jina.ai": APP / "web" / "extracao" / "jina.py", "comunicaapi.pje.jus.br": APP / "djen" / "cliente.py"}
    for p in APP.rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        for dominio, dono in pontos.items():
            if dominio in t:
                assert p in (dono, APP / "nucleo" / "config.py"), (dominio, p)
        if "anthropic.Anthropic(" in t or "AsyncAnthropic(" in t or '"claude"' in t and "subprocess" in t:
            assert p == APP / "nucleo" / "ia" / "backends.py", p


@pytest.mark.parametrize("partes, tem, nao_tem", [
    ("djen", ["djen"], ["analisar", "lote", "orcamento"]),
    ("web", ["analisar", "lote", "orcamento"], ["djen"]),
    ("web,djen", ["analisar", "djen", "custos"], []),
])
def test_partes_desligadas_somem_da_cli(settings, monkeypatch, capsys, partes, tem, nao_tem):
    _exige(partes)
    monkeypatch.setattr(settings, "partes", partes)
    from app.__main__ import main

    with pytest.raises(SystemExit):
        main(["--help"])
    ajuda = capsys.readouterr().out
    assert "custos" in ajuda
    for c in tem:
        assert c in ajuda
    for c in nao_tem:
        assert f"    {c} " not in ajuda and f"{{{c}" not in ajuda and f",{c}" not in ajuda and f"{c}," not in ajuda


@pytest.mark.parametrize("partes, rotas, ausentes", [
    ("djen", ["/djen/processo"], ["/analisar", "/orcamento"]),
    ("web", ["/analisar", "/orcamento"], ["/djen/processo"]),
])
def test_partes_desligadas_somem_da_api(settings, monkeypatch, partes, rotas, ausentes):
    _exige(partes)
    monkeypatch.setattr(settings, "partes", partes)
    from app.api import criar_app

    caminhos = TestClient(criar_app()).get("/openapi.json").json()["paths"]
    assert "/health" in caminhos and "/admin/custos" in caminhos
    assert all(r in caminhos for r in rotas)
    assert not any(r in caminhos for r in ausentes)


def test_partes_invalidas_sao_recusadas():
    from app.nucleo.config import Settings

    with pytest.raises(ValueError, match="PARTES desconhecidas: whatsapp"):
        Settings(_env_file=None, partes="web,whatsapp")


def test_parte_pedida_mas_ausente_e_ignorada(monkeypatch):
    # projeto que copiou só o núcleo e o DJEN: o padrão "web,djen" não quebra
    import importlib.util as iu

    from app.nucleo.config import Settings

    real = iu.find_spec
    monkeypatch.setattr(iu, "find_spec", lambda nome, *a: None if nome == "app.web" else real(nome, *a))
    assert Settings(_env_file=None).partes_ligadas == ("djen",)
