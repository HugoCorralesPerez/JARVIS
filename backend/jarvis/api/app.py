"""Aplicación web: API, canal en vivo e interfaz, todo en el mismo puerto y solo para este Mac."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from .. import __version__
from ..bootstrap import Lifecycle, build
from ..core.config import Config
from ..core.errors import JarvisError, explain
from ..llm.base import Provider
from .routes import agents, automations, chat, knowledge, projects, runs, settings, system, voice
from .security import Guard, cookie_header, session_key

log = logging.getLogger("jarvis.api")

MISSING_UI = """<!doctype html><html lang="es"><meta charset="utf-8"><title>JARVIS</title>
<body style="font:16px system-ui;background:#0b0f14;color:#dfe7ee;display:grid;place-items:center;height:100vh;margin:0">
<main style="max-width:32rem"><h1>Falta construir la interfaz</h1><p>JARVIS está en marcha, pero su interfaz no se ha compilado todavía.
Ejecuta <code>./jarvis setup</code> en la carpeta del proyecto y recarga esta página.</p></main>"""


def create_app(config: Config | None = None, providers: dict[str, Provider] | None = None) -> FastAPI:
    config = config or Config.load()
    services = build(config, providers)
    key = session_key(config)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        lifecycle = Lifecycle(services)
        await lifecycle.start()
        services.bus.emit("system.started", f"JARVIS {__version__} en marcha")
        try:
            yield
        finally:
            services.bus.emit("system.stopped", "JARVIS se ha cerrado")
            await lifecycle.stop()

    app = FastAPI(title="JARVIS", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    app.state.services = services
    for module in (system, chat, agents, runs, projects, automations, knowledge, settings, voice):
        app.include_router(module.router, prefix="/api")
    _errors(app)
    _interface(app, config, key)
    app.add_middleware(Guard, config=config, key=key)
    return app


def _errors(app: FastAPI) -> None:
    def reply(status: int, code: str, message: str, details: object = None) -> JSONResponse:
        body = {"code": code, "message": message}
        return JSONResponse({**body, "details": details} if details is not None else body, status)

    @app.exception_handler(JarvisError)
    async def domain(_: Request, error: JarvisError) -> JSONResponse:
        return JSONResponse(error.to_dict(), error.status)

    @app.exception_handler(RequestValidationError)
    async def request(_: Request, error: RequestValidationError) -> JSONResponse:
        problems = explain(error.errors())
        return reply(422, "invalid", problems[0]["message"], problems)

    @app.exception_handler(ValidationError)
    async def model(_: Request, error: ValidationError) -> JSONResponse:
        problems = explain(error.errors())
        return reply(422, "invalid", problems[0]["message"], problems)

    @app.exception_handler(HTTPException)
    async def http(_: Request, error: HTTPException) -> JSONResponse:
        messages = {404: "Esa dirección no existe", 405: "Esa operación no está permitida aquí"}
        return reply(error.status_code, "http_error", messages.get(error.status_code, str(error.detail)))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        log.exception("Fallo inesperado en %s %s", request.method, request.url.path)
        app.state.services.bus.emit(
            "system.error", f"Fallo interno en {request.method} {request.url.path}: {type(error).__name__}", level="error"
        )
        return reply(500, "internal", "Algo ha fallado por dentro. Ha quedado anotado en Actividad y en el registro técnico.")


def _interface(app: FastAPI, config: Config, key: str) -> None:
    root = config.frontend_dist

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> Response:
        if path.startswith("api/"):
            raise HTTPException(404)
        target = (root / path).resolve()
        if path and target.is_relative_to(root.resolve()) and target.is_file():
            forever = path.startswith("assets/")
            return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable" if forever else "no-cache"})
        if Path(path).suffix:
            raise HTTPException(404)
        index = root / "index.html"
        response: Response = FileResponse(index) if index.is_file() else HTMLResponse(MISSING_UI)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Set-Cookie"] = cookie_header(key)
        return response
