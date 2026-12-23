"""Estado general, métricas, registro, avisos, copias de seguridad y canal en vivo."""

from __future__ import annotations

import asyncio
import shutil
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ... import __version__
from ...core.errors import NotFound
from ..common import S

router = APIRouter(tags=["Sistema"])


@router.get("/health")
async def health() -> dict[str, Any]:
    """Única ruta sin sesión: solo dice que JARVIS está vivo."""
    return {"ok": True, "name": "JARVIS", "version": __version__}


@router.get("/overview")
async def overview(s: S) -> dict[str, Any]:
    return s.observer.overview()


@router.get("/resources")
async def resources(s: S) -> dict[str, Any]:
    return await s.observer.resources()


@router.get("/metrics")
async def metrics(s: S, hours: int = 24) -> dict[str, Any]:
    return s.observer.metrics(min(max(hours, 1), 24 * 180))


@router.get("/events")
async def events(
    s: S,
    group: str = "",
    text: str = "",
    run_id: str | None = None,
    project_id: str | None = None,
    before: int | None = None,
    limit: int = 60,
) -> dict[str, Any]:
    return s.observer.events(group=group, text=text, run_id=run_id, project_id=project_id, before=before, limit=min(max(limit, 1), 300))


@router.get("/tool-calls")
async def tool_calls(
    s: S, agent_id: str = "", tool: str = "", status: str = "", level: int | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    return s.observer.tool_calls(agent_id=agent_id, tool=tool, status=status, level=level, limit=min(max(limit, 1), 500))


@router.get("/search")
async def search(s: S, q: str = "") -> list[dict[str, str]]:
    return s.observer.search(q)


# ── Avisos ───────────────────────────────────────────────────────────
class Read(BaseModel):
    ids: list[str] | None = None  # sin lista: todos


@router.get("/notifications")
async def notifications(s: S, limit: int = 60) -> list[dict[str, Any]]:
    return s.db.all("SELECT * FROM notifications ORDER BY read, created_at DESC LIMIT ?", (min(max(limit, 1), 300),))


@router.post("/notifications/read", status_code=204)
async def read(s: S, body: Read) -> None:
    if body.ids is None:
        s.db.execute("UPDATE notifications SET read = 1 WHERE read = 0")
    else:
        s.db.executemany("UPDATE notifications SET read = 1 WHERE id = ?", [(i,) for i in body.ids])
    s.bus.emit("notification.read", persist=False)


# ── Salud y copias ───────────────────────────────────────────────────
@router.get("/doctor")
async def doctor(s: S) -> list[dict[str, Any]]:
    """Comprobaciones reales de cada pieza, con lo que hay que hacer si algo falta."""
    provider = s.models.providers["ollama"]
    state, voice, sandbox = await asyncio.gather(provider.health(), s.voice.status(), asyncio.to_thread(s.sandbox.status))
    installed = {m.name for m in await provider.models()}
    needed = {s.models.profile(f"agent:{a['id']}", s.runner.profile_of(a)).model for a in s.agents.list() if a["enabled"]}
    needed |= {s.models.profile(role).model for role in ("planner", "auditor", "memory")} | {s.settings.models.default.model}
    missing = sorted(needed - installed)
    disk = shutil.disk_usage(s.config.data_dir)
    embedding = s.models.embedding_model
    return [
        _check("Base de datos", s.db.integrity(), "Íntegra", "Dañada: restaura una copia con «./jarvis restore»"),
        _check("Motor de modelos", state.ok, f"Ollama {state.version}", state.detail),
        _check("Modelos de lenguaje", not missing, ", ".join(sorted(needed)), f"Sin descargar: {', '.join(missing)}"),
        _check("Búsqueda semántica", embedding in installed, embedding, f"Falta {embedding}: mientras tanto se busca por palabras"),
        _check(
            "Entorno aislado", sandbox["ok"], "Los programas se ejecutan sin red ni acceso a tus archivos", "; ".join(sandbox["problems"])
        ),
        _check(
            "Transcripción de voz",
            voice["transcription"]["ok"],
            voice["transcription"]["engine"],
            "; ".join(voice["transcription"]["problems"]),
        ),
        _check("Voz hablada", voice["speech"]["ok"], f"{voice['speech']['voices']} voces de macOS", "macOS no ha devuelto ninguna voz"),
        _check("Espacio en disco", disk.free > 10**10, f"{disk.free / 1e9:.0f} GB libres", f"Solo quedan {disk.free / 1e9:.1f} GB"),
    ]


def _check(name: str, ok: bool, good: str, bad: str) -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": good if ok else bad}


@router.get("/backups")
async def backups(s: S) -> list[dict[str, Any]]:
    files = sorted(s.config.backups_dir.glob("jarvis-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.name, "size": p.stat().st_size, "created_at": p.stat().st_mtime} for p in files]


@router.post("/backups", status_code=201)
async def backup(s: S) -> dict[str, Any]:
    path = await asyncio.to_thread(s.db.backup, s.config.backups_dir)
    if not path.is_file():
        raise NotFound("La copia no se ha creado")
    s.bus.emit("backup.created", f"Copia de seguridad creada: {path.name}", actor="user")
    return {"name": path.name, "size": path.stat().st_size}


# ── Canal en vivo ────────────────────────────────────────────────────
@router.websocket("/ws")
async def live(socket: WebSocket) -> None:
    """Todo lo que ocurre, en el momento en que ocurre. Solo de salida: las órdenes van por la API."""
    await socket.accept()
    subscription = socket.app.state.services.bus.subscribe()

    async def send() -> None:
        await socket.send_json({"type": "system.hello", "data": {"version": __version__}})
        while True:
            await socket.send_json((await subscription.get()).to_dict())

    sender = asyncio.create_task(send())
    try:
        while True:
            await socket.receive_text()  # el cliente solo envía latidos
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        sender.cancel()
        subscription.close()
