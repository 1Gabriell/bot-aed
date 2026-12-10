"""Validação e normalização de URLs (SISTEMA.md, seção 2, passo 1)."""
from __future__ import annotations

import hashlib
import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

TAMANHO_MAXIMO = 2048
_SUFIXOS_INTERNOS = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class UrlInvalida(ValueError):
    """URL recusada antes de qualquer chamada externa."""


def _host_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def validar_url(url: str) -> str:
    """Devolve a URL normalizada ou levanta `UrlInvalida`.

    Recusa: esquema diferente de http/https, URL longa demais, credenciais na URL, localhost e
    nomes internos, IP privado/loopback/reservado e hosts numéricos (ex.: `http://2130706433/`).
    Não resolve DNS: quem busca a página é o Jina, fora da nossa rede (DECISOES.md D-024).
    """
    if not isinstance(url, str) or not url.strip():
        raise UrlInvalida("URL vazia")
    url = url.strip()
    if len(url) > TAMANHO_MAXIMO:
        raise UrlInvalida(f"URL com mais de {TAMANHO_MAXIMO} caracteres")
    if any(c.isspace() for c in url):
        raise UrlInvalida("URL com espaços")
    try:
        partes = urlsplit(url)
        porta = partes.port
    except ValueError as e:
        raise UrlInvalida(f"URL malformada: {e}") from None
    if partes.scheme.lower() not in ("http", "https"):
        raise UrlInvalida("só são aceitas URLs http:// ou https://")
    if partes.username or partes.password:
        raise UrlInvalida("URL com usuário/senha não é aceita")
    host = (partes.hostname or "").rstrip(".").lower()
    if not host:
        raise UrlInvalida("URL sem domínio")
    if host == "localhost" or host.endswith(_SUFIXOS_INTERNOS):
        raise UrlInvalida("endereço local não é aceito")
    ip = _host_ip(host)
    if ip is not None:
        if not ip.is_global:
            raise UrlInvalida("IP privado, local ou reservado não é aceito")
    else:
        if re.fullmatch(r"(0x[0-9a-f]+|[0-9.]+)", host):
            raise UrlInvalida("host numérico não é aceito")
        if "." not in host:
            raise UrlInvalida("domínio sem ponto (nome interno) não é aceito")
    if porta == 0:
        raise UrlInvalida("porta inválida")
    return normalizar_url(url)


def normalizar_url(url: str) -> str:
    """Esquema e domínio em minúsculas, sem porta padrão, sem fragmento, caminho vazio vira `/`."""
    p = urlsplit(url.strip())
    esquema = p.scheme.lower()
    host = (p.hostname or "").rstrip(".").lower()
    if ":" in host:  # IPv6
        host = f"[{host}]"
    porta = p.port
    if porta and not ((esquema == "http" and porta == 80) or (esquema == "https" and porta == 443)):
        host = f"{host}:{porta}"
    caminho = p.path or "/"
    return urlunsplit((esquema, host, caminho, p.query, ""))


def sha256_url(url_normalizada: str) -> str:
    return hashlib.sha256(url_normalizada.encode("utf-8")).hexdigest()


def slug_url(url: str, tamanho: int = 60) -> str:
    """Mesmo formato dos slugs dos experimentos: `https://www.gov.br/pt-br` -> `gov_br_pt_br`."""
    s = re.sub(r"^https?://(www\.)?", "", url.strip()).strip("/")
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return s[:tamanho].strip("_") or "pagina"
