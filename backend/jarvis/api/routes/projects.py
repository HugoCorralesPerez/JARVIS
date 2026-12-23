"""Proyectos, tareas y planificación."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...core.errors import Conflict
from ...core.util import dumps
from ...projects.service import CLOSED, ProjectIn, ProjectPlan, TaskIn
from ..common import S

router = APIRouter(tags=["Proyectos"])


class Instruction(BaseModel):
    instruction: str = Field(min_length=8, max_length=8000)


class FromPlan(BaseModel):
    plan: ProjectPlan
    due_date: str | None = None


class RunTask(BaseModel):
    agent_id: str | None = None
    notes: str = Field("", max_length=4000)


@router.get("/projects")
async def projects(s: S, archived: bool = False) -> list[dict[str, Any]]:
    return s.projects.list(archived)


@router.post("/projects", status_code=201)
async def create(s: S, body: ProjectIn) -> dict[str, Any]:
    return s.projects.create(body)


@router.post("/projects/propose")
async def propose(s: S, body: Instruction) -> ProjectPlan:
    """De una frase a un plan con tareas y dependencias. No crea nada hasta que lo aceptes."""
    known = await s.memory.context(body.instruction)
    return await s.projects.propose(body.instruction, s.agents.workers(), "\n".join(f"- {m['content']}" for m in known))


@router.post("/projects/from-plan", status_code=201)
async def from_plan(s: S, body: FromPlan) -> dict[str, Any]:
    return s.projects.create_from_plan(body.plan, due_date=body.due_date)


@router.get("/projects/{project_id}")
async def detail(s: S, project_id: str) -> dict[str, Any]:
    return {
        **s.projects.get(project_id),
        "tasks": s.projects.tasks(project_id),
        "health": s.projects.health(project_id),
        "folder": str(s.projects.workspace(project_id)),
    }


@router.patch("/projects/{project_id}")
async def update(s: S, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return s.projects.update(project_id, body)


@router.delete("/projects/{project_id}", status_code=204)
async def delete(s: S, project_id: str) -> None:
    s.projects.delete(project_id)


@router.get("/projects/{project_id}/timeline")
async def timeline(s: S, project_id: str) -> dict[str, Any]:
    return s.projects.timeline(project_id)


@router.get("/projects/{project_id}/history")
async def history(s: S, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
    return s.projects.history(project_id, min(max(limit, 1), 500))


@router.post("/projects/{project_id}/report", status_code=201)
async def report(s: S, project_id: str) -> dict[str, Any]:
    artifact, _ = s.artifacts.write_report(s.projects, project_id, "manager")
    return artifact


# ── Tareas ───────────────────────────────────────────────────────────
@router.get("/tasks")
async def tasks(
    s: S, project_id: str | None = None, status: str | None = None, agent_id: str | None = None, open_only: bool = False, limit: int = 300
) -> list[dict[str, Any]]:
    return s.projects.tasks(project_id, status=status, agent_id=agent_id, open_only=open_only, limit=min(max(limit, 1), 1000))


@router.post("/projects/{project_id}/tasks", status_code=201)
async def create_task(s: S, project_id: str, body: TaskIn) -> dict[str, Any]:
    return s.projects.create_task(project_id, body)


@router.get("/tasks/{task_id}")
async def task(s: S, task_id: str) -> dict[str, Any]:
    return s.projects.task(task_id)


@router.patch("/tasks/{task_id}")
async def update_task(s: S, task_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return s.projects.update_task(task_id, body)


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(s: S, task_id: str) -> None:
    s.projects.delete_task(task_id)


@router.post("/tasks/{task_id}/run", status_code=201)
async def run_task(s: S, task_id: str, body: RunTask) -> dict[str, Any]:
    """Encarga la tarea al agente. Al terminar guarda el resultado: queda hecha, o «En revisión» si el auditor puso reparos."""
    item = s.projects.task(task_id)
    if item["status"] in CLOSED:
        raise Conflict("Esa tarea ya está cerrada")
    if item["waiting_for"]:
        raise Conflict(f"Antes hay que terminar: {', '.join(item['waiting_for'])}")
    busy = s.db.one(
        "SELECT 1 AS yes FROM runs WHERE project_task_id = ? AND status NOT IN ('completed', 'failed', 'cancelled')", (task_id,)
    )
    if busy:
        raise Conflict("Ya hay un agente trabajando en esta tarea")
    project = s.projects.get(item["project_id"])
    previous = [t for t in s.projects.tasks(project["id"]) if t["id"] in item["depends_on"] and t["result"].strip()]
    context = "".join(f"\n\nResultado de «{t['title']}»:\n{t['result'][:3000]}" for t in previous)
    brief = (
        f"Proyecto «{project['name']}». {project['description']}\nObjetivos: {dumps(project['objectives'])}\n\n"
        f"Tarea: {item['title']}\n{item['description']}{context}" + (f"\n\nIndicaciones: {body.notes}" if body.notes else "")
    )
    run = s.missions.assign(
        body.agent_id or item["agent_id"] or "strategist", brief, title=item["title"], project_id=project["id"], project_task_id=task_id
    )
    s.projects.update_task(task_id, {"status": "in_progress"})
    return run
