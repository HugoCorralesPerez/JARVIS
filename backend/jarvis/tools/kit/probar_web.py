"""Probar una web hecha con http.server sin red: la petición se entrega directamente a su manejador.

    from probar_web import pedir

    r = pedir(Manejador, "POST", "/api/tareas", {"titulo": "Comprar pan"})
    assert r.status == 200 and r.json()["titulo"] == "Comprar pan"

Está al alcance de los programas que escriben los agentes, que corren en un entorno aislado donde un servidor no puede arrancar.
"""

from __future__ import annotations

import io
import json
from http.client import HTTPResponse
from types import SimpleNamespace
from typing import Any


class _Cable:
    """Lo que un manejador espera de una conexión: de dónde leer y a dónde escribir."""

    def __init__(self, incoming: bytes = b""):
        self._incoming = io.BytesIO(incoming)
        self.sent = b""

    def makefile(self, *_: Any, **__: Any) -> io.BytesIO:
        return self._incoming

    def sendall(self, data: bytes) -> None:
        self.sent += bytes(data)

    def __getattr__(self, name: str) -> Any:  # settimeout, setsockopt, close…: aquí no hacen nada
        return lambda *_, **__: None


class Respuesta:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status = self.status_code = status
        self.headers = headers
        self.data = body

    @property
    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.data)

    def __repr__(self) -> str:
        return f"<{self.status} {self.text[:200]!r}>"


def pedir(manejador: Any, metodo: str = "GET", ruta: str = "/", datos: Any = None, cabeceras: dict[str, str] | None = None) -> Respuesta:
    """Hace una petición. `datos` se envía como JSON, o tal cual si ya es texto. Si el manejador falla, se ve su error."""
    body = (
        b"" if datos is None else datos if isinstance(datos, bytes) else (datos if isinstance(datos, str) else json.dumps(datos)).encode()
    )
    headers = {"Host": "localhost", "Connection": "close"}
    if datos is not None:
        headers |= {"Content-Type": "application/json", "Content-Length": str(len(body))}
    headers |= cabeceras or {}
    lines = [f"{metodo.upper()} {ruta} HTTP/1.1", *(f"{name}: {value}" for name, value in headers.items()), "", ""]
    cable = _Cable("\r\n".join(lines).encode() + body)
    server = SimpleNamespace(server_name="localhost", server_port=8000, server_address=("localhost", 8000))
    manejador(cable, ("127.0.0.1", 0), server)
    if not cable.sent:
        raise AssertionError(f"{metodo.upper()} {ruta}: el manejador no ha contestado nada")
    answer = HTTPResponse(_Cable(cable.sent), method=metodo.upper())  # type: ignore[arg-type]
    answer.begin()
    return Respuesta(answer.status, dict(answer.getheaders()), answer.read())
