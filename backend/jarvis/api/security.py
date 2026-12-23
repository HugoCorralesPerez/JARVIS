"""Quién puede hablar con la API.

JARVIS escucha solo en 127.0.0.1, pero cualquier web abierta en tu navegador podría intentar llamarlo. Lo impiden:
  · el nombre del servidor debe ser el esperado (frena el «DNS rebinding»);
  · el origen debe ser la propia interfaz (frena peticiones cruzadas y WebSockets ajenos);
  · toda la API exige una sesión: una cookie que JavaScript no puede leer y que nunca viaja a otros sitios;
  · una política de contenido estricta: la interfaz no carga ni envía nada fuera de este Mac.
"""

from __future__ import annotations

import hmac
import json
import secrets
from http.cookies import CookieError, SimpleCookie
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..core.config import Config

COOKIE = "jarvis_session"
SAFE = {"GET", "HEAD", "OPTIONS"}
OPEN = {"/api/health"}
MAX_JSON = 4 * 1024**2
MAX_UPLOAD = 210 * 1024**2
UPLOADS = ("/api/documents", "/api/voice/transcribe")


def session_key(config: Config) -> str:
    """Se crea la primera vez y solo la puede leer tu usuario."""
    path = config.data_dir / "session.key"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def policy(port: int) -> str:
    return "; ".join(
        (
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self' 'unsafe-inline'",  # los gráficos y el lienzo colocan elementos con estilos en línea
            "img-src 'self' data: blob:",
            "media-src 'self' blob:",
            "font-src 'self'",
            f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-src 'self'",
            "frame-ancestors 'self'",
        )
    )


class Guard:
    def __init__(self, app: ASGIApp, config: Config, key: str):
        self._app = app
        self._key = key
        self._hosts = {f"127.0.0.1:{config.port}", f"localhost:{config.port}"}
        self._origins = {f"http://{host}" for host in self._hosts}
        self._headers = [
            (b"content-security-policy", policy(config.port).encode()),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"microphone=(self), camera=(), geolocation=(), display-capture=(), payment=(), usb=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-origin"),
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if problem := self._refuse(scope, headers):
            await self._reject(scope, receive, send, *problem)
            return
        if scope["type"] == "websocket":
            await self._app(scope, receive, send)
            return
        limit = MAX_UPLOAD if scope["path"].startswith(UPLOADS) else MAX_JSON
        if int(headers.get("content-length") or 0) > limit:
            await self._reject(scope, receive, send, 413, "too_large", "El envío es demasiado grande")
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                return {"type": "http.disconnect"}
            return message

        async def protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *[h for h in self._headers if h[0] not in present]]
            await send(message)

        await self._app(scope, counted, protected)

    # ── Decisión ─────────────────────────────────────────────────────
    def _refuse(self, scope: Scope, headers: dict[str, str]) -> tuple[int, str, str] | None:
        if headers.get("host", "").lower() not in self._hosts:
            return 421, "wrong_host", "JARVIS solo responde en este Mac"
        socket = scope["type"] == "websocket"
        origin, site = headers.get("origin"), headers.get("sec-fetch-site")
        if origin is not None and origin not in self._origins:
            return 403, "wrong_origin", "Petición de otro sitio web: bloqueada"
        if not scope["path"].startswith("/api/") or scope["path"] in OPEN:
            return None
        if site not in (None, "same-origin", "none"):
            return 403, "wrong_origin", "Petición de otro sitio web: bloqueada"
        bearer = headers.get("authorization", "").removeprefix("Bearer ")
        if bearer and hmac.compare_digest(bearer.encode(), self._key.encode()):
            return None  # herramientas de línea de comandos del propio usuario
        if not hmac.compare_digest(self._cookie(headers).encode(), self._key.encode()):
            return 401, "no_session", "La sesión no es válida: recarga la página"
        if origin is None and (socket or scope["method"] not in SAFE):
            return 403, "wrong_origin", "Falta el origen de la petición"
        return None

    @staticmethod
    def _cookie(headers: dict[str, str]) -> str:
        try:
            jar = SimpleCookie(headers.get("cookie", ""))
        except CookieError:
            return ""
        return jar[COOKIE].value if COOKIE in jar else ""

    async def _reject(self, scope: Scope, receive: Receive, send: Send, status: int, code: str, message: str) -> None:
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008, "reason": code})
            return
        body = json.dumps({"code": code, "message": message}, ensure_ascii=False).encode()
        start: dict[str, Any] = {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *self._headers],
        }
        await send(start)
        await send({"type": "http.response.body", "body": body})


def cookie_header(key: str) -> str:
    return f"{COOKIE}={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
