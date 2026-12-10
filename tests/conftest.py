"""Fixtures comuns. Os testes nunca usam rede: conexões TCP são bloqueadas e o Jina é
simulado com `respx`; a IA usa um backend falso."""
from __future__ import annotations

import socket
from pathlib import Path

import pytest

from app.nucleo import config
from app.nucleo.config import RAIZ, Settings

FIXTURES_JINA = RAIZ / "experimentos" / "2026-12-10-sites-teste" / "raw"
EXPERIMENTO_SUBAGENTE = RAIZ / "experimentos" / "2026-12-09-subagente-claude-code"


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    original = socket.socket.connect

    def bloqueado(self, addr, *a, **k):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise RuntimeError(f"teste tentou acessar a rede: {addr!r}")
        return original(self, addr, *a, **k)

    monkeypatch.setattr(socket.socket, "connect", bloqueado)


@pytest.fixture
def settings(tmp_path: Path, monkeypatch) -> Settings:
    """Settings isoladas: dados e saídas em pasta temporária, chave falsa, sem ler o `.env`."""
    s = Settings(
        _env_file=None,
        jina_api_key="jina_teste_falsa",
        dir_dados=tmp_path / "data",
        dir_saidas=tmp_path / "saidas",
        jina_espera_retry_s=0,
    )
    monkeypatch.setattr(config, "get_settings", lambda: s)
    from app.nucleo.usage import store

    monkeypatch.setattr(store, "_stores", {})
    try:  # a parte web pode não existir (projeto que usa só o núcleo e o DJEN, D-055)
        from app.web import orcamento as budget
    except ModuleNotFoundError:
        pass
    else:
        monkeypatch.setattr(budget, "_guarda", None)
    return s


@pytest.fixture
def store(settings):
    from app.nucleo.usage.store import store_padrao

    return store_padrao()
