"""Misiones, autorizaciones y archivos producidos."""

from __future__ import annotations

import subprocess
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ...knowledge.parsers import extract
from ..common import S, send_file

router = APIRouter(tags=["Misiones"])
PREVIEW = 200_000


class Limits(BaseModel):
    max_llm_calls: int | None = Field(None, ge=4, le=1000)
    max_tool_calls: int | None = Field(None, ge=4, le=2000)
    max_tokens: int | None = Field(None, ge=5000, le=10_000_000)
    max_minutes: int | None = Field(None, ge=1, le=480)


class Options(BaseModel):
    review_plan: bool | None = None
    audit: bool | None = None
    max_attempts: int | None = Field(None, ge=1, le=4)
    max_parallel: int | None = Field(None, ge=1, le=4)
    limits: Limits = Limits()


class NewRun(BaseModel):
    goal: str = Field(min_length=5, max_length=20_000)
    title: str = Field("", max_length=160)
    project_id: str | None = None
    documents: list[str] = Field(default_factory=list, max_length=20)
    options: Options = Options()


class Decision(BaseModel):
    approve: bool
    scope: Literal["once", "run"] = "once"
    note: str = Field("", max_length=500)


@router.get("/runs")
async def runs(
    s: S, status: str | None = None, project_id: str | None = None, agent_id: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    return s.missions.list(status=status, project_id=project_id, agent_id=agent_id, limit=min(max(limit, 1), 200))


@router.post("/runs", status_code=201)
async def create(s: S, body: NewRun) -> dict[str, Any]:
    options = body.options.model_dump(exclude_none=True)
    return s.missions.create(body.goal, title=body.title, project_id=body.project_id, documents=body.documents, options=options)


@router.get("/runs/{run_id}")
async def detail(s: S, run_id: str) -> dict[str, Any]:
    return s.missions.detail(run_id)


@router.delete("/runs/{run_id}", status_code=204)
async def delete(s: S, run_id: str) -> None:
    s.missions.delete(run_id)


@router.post("/runs/{run_id}/pause")
async def pause(s: S, run_id: str) -> dict[str, Any]:
    return s.missions.pause(run_id)


@router.post("/runs/{run_id}/resume")
async def resume(s: S, run_id: str) -> dict[str, Any]:
    return s.missions.resume(run_id)


@router.post("/runs/{run_id}/cancel")
async def cancel(s: S, run_id: str) -> dict[str, Any]:
    return s.missions.cancel(run_id)


@router.put("/runs/{run_id}/plan")
async def edit_plan(s: S, run_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    s.missions.edit_plan(run_id, plan)
    return s.missions.detail(run_id)


# ── Autorizaciones ───────────────────────────────────────────────────
@router.get("/approvals")
async def approvals(s: S, status: str = "pending", limit: int = 100) -> list[dict[str, Any]]:
    return s.approvals.list(None if status == "all" else status, min(max(limit, 1), 300))


@router.post("/approvals/{approval_id}")
async def decide(s: S, approval_id: str, body: Decision) -> dict[str, Any]:
    return s.approvals.decide(approval_id, body.approve, scope=body.scope, note=body.note)


# ── Archivos producidos ──────────────────────────────────────────────
@router.get("/artifacts")
async def artifacts(s: S, run_id: str | None = None, project_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    return s.artifacts.list(run_id=run_id, project_id=project_id, limit=min(max(limit, 1), 500))


@router.get("/artifacts/{artifact_id}")
async def artifact(s: S, artifact_id: str) -> dict[str, Any]:
    """Ficha del archivo y, si se puede leer como texto, su contenido."""
    row, path = s.artifacts.get(artifact_id), s.artifacts.file(artifact_id)
    text = None
    if path.suffix.lower() in {".docx", ".pptx", ".xlsx"}:
        text = "\n\n".join(section.text for section in (await extract(path)).sections)[:PREVIEW]
    elif path.stat().st_size < 2_000_000:
        raw = path.read_bytes()
        text = None if b"\0" in raw[:4096] else raw.decode("utf-8", errors="replace")[:PREVIEW]
    return {**row, "text": text}


@router.get("/artifacts/{artifact_id}/file")
async def artifact_file(s: S, artifact_id: str, download: bool = False) -> FileResponse:
    path = s.artifacts.file(artifact_id)
    return send_file(path, path.name, download)


@router.post("/artifacts/{artifact_id}/reveal", status_code=204)
async def reveal(s: S, artifact_id: str) -> None:
    """Lo muestra en el Finder."""
    subprocess.Popen(
        ["/usr/bin/open", "-R", "--", str(s.artifacts.file(artifact_id))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


@router.post("/artifacts/{artifact_id}/knowledge", status_code=201)
async def to_knowledge(s: S, artifact_id: str) -> dict[str, Any]:
    """Guarda una copia en Conocimiento para poder consultarla y citarla."""
    row, path = s.artifacts.get(artifact_id), s.artifacts.file(artifact_id)
    return s.knowledge.add(
        path.name, path.read_bytes(), folder="Resultados", project_id=row["project_id"], origin="agent", title=row["title"]
    )
