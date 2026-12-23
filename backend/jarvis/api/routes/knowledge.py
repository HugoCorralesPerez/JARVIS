"""Documentos y memoria."""

from __future__ import annotations

import subprocess
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ...core.errors import Invalid, JarvisError
from ...core.util import now_iso, today
from ...knowledge.parsers import SUPPORTED
from ..common import S, send_file

router = APIRouter()
MAX_FILES = 30


# ── Documentos ───────────────────────────────────────────────────────
class DocumentChanges(BaseModel):
    title: str | None = Field(None, max_length=200)
    folder: str | None = Field(None, max_length=240)
    project_id: str | None = None


@router.get("/documents", tags=["Conocimiento"])
async def documents(s: S, folder: str | None = None, project_id: str | None = None, text: str = "") -> dict[str, Any]:
    return {
        "items": s.knowledge.list(folder=folder, project_id=project_id, text=text),
        "folders": s.knowledge.folders(),
        "supported": sorted(SUPPORTED),
        "inbox": str(s.config.inbox_dir),
    }


@router.post("/documents", status_code=201, tags=["Conocimiento"])
async def upload(
    s: S,
    files: Annotated[list[UploadFile], File()],
    folder: Annotated[str, Form()] = "",
    project_id: Annotated[str, Form()] = "",
    conversation_id: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    """Cada archivo se acepta o se rechaza por separado: uno malo no estropea el resto."""
    if len(files) > MAX_FILES:
        raise Invalid(f"Como máximo {MAX_FILES} archivos a la vez")
    if project_id:
        s.projects.get(project_id)
    accepted, rejected = [], []
    for file in files:
        name = file.filename or "archivo"
        try:
            accepted.append(
                s.knowledge.add(
                    name,
                    await file.read(),
                    folder=folder,
                    project_id=project_id or None,
                    conversation_id=conversation_id or None,
                    origin="chat" if conversation_id else "upload",
                )
            )
        except JarvisError as error:
            rejected.append({"filename": name, "message": error.message})
    if rejected and not accepted:
        raise Invalid(f"{rejected[0]['filename']}: {rejected[0]['message']}", details=rejected)
    return {"documents": accepted, "rejected": rejected}


@router.get("/documents/{document_id}", tags=["Conocimiento"])
async def document(s: S, document_id: str) -> dict[str, Any]:
    return s.knowledge.get(document_id)


@router.patch("/documents/{document_id}", tags=["Conocimiento"])
async def update_document(s: S, document_id: str, body: DocumentChanges) -> dict[str, Any]:
    return s.knowledge.update(document_id, body.model_dump(exclude_unset=True))


@router.delete("/documents/{document_id}", status_code=204, tags=["Conocimiento"])
async def delete_document(s: S, document_id: str) -> None:
    s.knowledge.delete(document_id)


@router.post("/documents/{document_id}/reindex", tags=["Conocimiento"])
async def reindex(s: S, document_id: str) -> dict[str, Any]:
    return s.knowledge.reindex(document_id)


@router.get("/documents/{document_id}/chunks", tags=["Conocimiento"])
async def chunks(s: S, document_id: str, start: int = 0, limit: int = 40) -> list[dict[str, Any]]:
    return s.knowledge.chunks(document_id, max(start, 0), min(max(limit, 1), 200))


@router.get("/documents/{document_id}/file", tags=["Conocimiento"])
async def document_file(s: S, document_id: str, download: bool = False) -> FileResponse:
    return send_file(s.knowledge.file(document_id), s.knowledge.get(document_id)["filename"], download)


@router.post("/inbox/reveal", status_code=204, tags=["Conocimiento"])
async def reveal_inbox(s: S) -> None:
    subprocess.Popen(["/usr/bin/open", "--", str(s.config.inbox_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@router.get("/knowledge/search", tags=["Conocimiento"])
async def search(s: S, q: str, folder: str | None = None, project_id: str | None = None, limit: int = 12) -> dict[str, Any]:
    if len(q.strip()) < 2:
        return {"items": [], "semantic": True}
    hits = await s.knowledge.search(q, limit=min(max(limit, 1), 40), folder=folder, project_id=project_id)
    return {"items": hits, "semantic": s.vectors.ready(s.models.embedding_model)}


# ── Memoria ──────────────────────────────────────────────────────────
MemoryType = Literal["episodic", "semantic", "project", "preference"]


class NewMemory(BaseModel):
    content: str = Field(min_length=3, max_length=2000)
    type: MemoryType = "semantic"
    subject: str = Field("", max_length=120)
    importance: int = Field(6, ge=1, le=10)
    project_id: str | None = None
    valid_until: str | None = None


class MemoryChanges(BaseModel):
    content: str | None = Field(None, min_length=4, max_length=2000)
    type: MemoryType | None = None
    importance: int | None = Field(None, ge=1, le=10)
    project_id: str | None = None
    valid_until: str | None = None


class Resolve(BaseModel):
    keep: Literal["new", "old", "both"]


class ForgetAll(BaseModel):
    type: MemoryType | None = None
    confirm: Literal["OLVIDAR"]


@router.get("/memories", tags=["Memoria"])
async def memories(
    s: S, type: str | None = None, status: str | None = None, project_id: str | None = None, text: str = "", limit: int = 200
) -> dict[str, Any]:
    items = s.memory.list(type=type, status=status, project_id=project_id, text=text, limit=min(max(limit, 1), 1000))
    return {"items": items, "stats": s.memory.stats()}


@router.post("/memories", status_code=201, tags=["Memoria"])
async def remember(s: S, body: NewMemory) -> dict[str, Any]:
    data = body.model_dump()
    return await s.memory.remember(data.pop("content"), **data)


@router.get("/memories/search", tags=["Memoria"])
async def search_memories(s: S, q: str, project_id: str | None = None, limit: int = 12) -> list[dict[str, Any]]:
    return await s.memory.search(q, project_id=project_id, limit=min(max(limit, 1), 50)) if len(q.strip()) > 1 else []


@router.get("/memories/export", tags=["Memoria"])
async def export(s: S) -> JSONResponse:
    """Todo lo que JARVIS recuerda de ti, en un archivo que puedes leer y guardar."""
    return JSONResponse(
        {"exported_at": now_iso(), "memories": s.memory.list(limit=100_000)},
        headers={"Content-Disposition": f"attachment; filename=memoria-jarvis-{today()}.json"},
    )


@router.post("/memories/forget", tags=["Memoria"])
async def forget_all(s: S, body: ForgetAll) -> dict[str, int]:
    return {"forgotten": s.memory.forget_all(body.type)}


@router.get("/memories/{memory_id}", tags=["Memoria"])
async def memory(s: S, memory_id: int) -> dict[str, Any]:
    return s.memory.detail(memory_id)


@router.patch("/memories/{memory_id}", tags=["Memoria"])
async def edit_memory(s: S, memory_id: int, body: MemoryChanges) -> dict[str, Any]:
    return await s.memory.edit(memory_id, body.model_dump(exclude_unset=True))


@router.delete("/memories/{memory_id}", status_code=204, tags=["Memoria"])
async def forget(s: S, memory_id: int) -> None:
    s.memory.forget(memory_id)


@router.post("/memories/{memory_id}/confirm", tags=["Memoria"])
async def confirm(s: S, memory_id: int) -> dict[str, Any]:
    return s.memory.confirm(memory_id)


@router.post("/memories/{memory_id}/restore", tags=["Memoria"])
async def restore(s: S, memory_id: int) -> dict[str, Any]:
    """Recupera un recuerdo sustituido o caducado que sigue siendo cierto."""
    return await s.memory.restore(memory_id)


@router.post("/memories/{memory_id}/resolve", tags=["Memoria"])
async def resolve(s: S, memory_id: int, body: Resolve) -> dict[str, Any]:
    return s.memory.resolve(memory_id, body.keep)
