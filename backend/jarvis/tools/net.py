"""Cliente HTTP para el exterior. Impide que un agente use la web para alcanzar tu red local o este mismo Mac."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
from collections.abc import Iterable
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

from ..core.errors import Denied, JarvisError, Unavailable

USER_AGENT = "jarvis-local-assistant/0.1"
MAX_BYTES = 4 * 1024**2
BUSY = {429, 503}  # la fuente limita las consultas: arXiv, por ejemplo, lo hace a menudo
PAUSE = 4.0


class WebError(JarvisError):
    code, status = "web_error", 502


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):  # algunas direcciones IPv6 llevan dentro una IPv4, que es la que cuenta
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded:
            ip = embedded
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


class PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Resuelve el nombre, comprueba la IP y se conecta a esa misma IP (evita el cambio de DNS entre medias)."""

    def __init__(self) -> None:
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if port not in (80, 443):
            raise Denied(f"Puerto {port} no permitido", code="blocked_address")
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise httpcore.ConnectError(f"No existe el dominio {host}") from None
        addresses = list(dict.fromkeys(str(item[4][0]) for item in found))
        if not addresses or not all(is_public(a) for a in addresses):
            raise Denied(f"«{host}» apunta a una red privada: acceso bloqueado", code="blocked_address")
        error: Exception | None = None
        for address in addresses[:4]:
            try:
                return await self._inner.connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as failure:
                error = failure
        raise error or httpcore.ConnectError("Sin conexión")

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Iterable[Any] | None = None
    ) -> httpcore.AsyncNetworkStream:
        raise Denied("Conexión no permitida", code="blocked_address")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def public_client() -> httpx.AsyncClient:
    transport = httpx.AsyncHTTPTransport()
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=ssl.create_default_context(), max_connections=4, network_backend=PublicOnlyBackend()
    )
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(20, connect=8),
        trust_env=False,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "es,en;q=0.8"},
    )


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Denied("Solo se admiten direcciones http y https", code="blocked_address")
    if parts.username or parts.password:
        raise Denied("La dirección no puede llevar credenciales", code="blocked_address")
    try:
        if not is_public(parts.hostname):
            raise Denied(f"«{parts.hostname}» es una dirección privada: acceso bloqueado", code="blocked_address")
    except ValueError:
        pass  # es un nombre, no una IP: se comprueba al conectar
    return url


async def fetch(
    url: str, *, client: httpx.AsyncClient | None = None, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None
) -> tuple[str, str, bytes]:
    """(dirección final, tipo de contenido, cuerpo). Cada redirección vuelve a pasar los controles."""
    owned = client is None
    client = client or public_client()
    waited = False
    try:
        for _ in range(6):
            check_url(url)
            async with client.stream("GET", url, params=params, headers=headers, follow_redirects=False) as response:
                if response.is_redirect and (location := response.headers.get("location")):
                    url, params = urljoin(str(response.url), location), None
                    continue
                if response.status_code in BUSY and not waited:
                    waited = True
                    asked = response.headers.get("retry-after", "")
                    await asyncio.sleep(min(float(asked), 10) if asked.isdigit() else PAUSE)
                    continue
                if response.status_code in BUSY:
                    raise WebError("Ahora mismo no admite más consultas. Prueba dentro de un rato o con otra fuente")
                if response.status_code >= 400:
                    raise WebError(f"La página respondió {response.status_code}")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        break
                return str(response.url), response.headers.get("content-type", ""), bytes(body[:MAX_BYTES])
        raise WebError("Demasiadas redirecciones")
    except (httpx.HTTPError, httpcore.NetworkError, httpcore.TimeoutException) as error:
        raise Unavailable(f"No se pudo acceder a la web: {str(error)[:160] or type(error).__name__}", code="web_unreachable") from None
    finally:
        if owned:
            await client.aclose()
