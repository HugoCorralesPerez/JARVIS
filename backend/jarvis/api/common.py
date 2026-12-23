"""Piezas compartidas por las rutas."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import Depends
from fastapi.responses import FileResponse
from starlette.requests import HTTPConnection

from ..core.services import Services


def _services(connection: HTTPConnection) -> Services:
    return connection.app.state.services


S = Annotated[Services, Depends(_services)]

# Lo que producen los agentes no es de fiar: se muestra sin poder ejecutar nada ni salir a la red.
INERT = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"
VIEWABLE = {".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".html", ".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".sql"}
PLAIN = {".txt", ".md", ".csv", ".json", ".py", ".js", ".ts", ".sql"}


def send_file(path: Path, name: str, download: bool) -> FileResponse:
    suffix = path.suffix.lower()
    inline = not download and suffix in VIEWABLE
    # Un PDF lo abre el visor del navegador, que ya está aislado y no funciona dentro de «sandbox».
    headers = {} if suffix == ".pdf" else {"Content-Security-Policy": INERT}
    return FileResponse(
        path,
        filename=name,
        media_type="text/plain; charset=utf-8" if suffix in PLAIN else None,
        content_disposition_type="inline" if inline else "attachment",
        headers={**headers, "Cache-Control": "no-store"},
    )
