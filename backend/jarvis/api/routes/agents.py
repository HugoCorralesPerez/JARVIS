"""Equipo de agentes y catálogo de herramientas."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...agents.registry import AgentIn
from ..common import S

router = APIRouter(tags=["Agentes"])


class Assignment(BaseModel):
    task: str = Field(min_length=5, max_length=20_000)
    title: str = Field("", max_length=160)
    deliverable: str = Field("", max_length=2000)
    audit: bool | None = None
    project_id: str | None = None
    documents: list[str] = Field(default_factory=list, max_length=20)


@router.get("/agents")
async def agents(s: S) -> list[dict[str, Any]]:
    return [{**a, "stats": s.agents.stats(a["id"])} for a in s.agents.list()]


@router.post("/agents", status_code=201)
async def create(s: S, body: AgentIn) -> dict[str, Any]:
    return s.agents.create(body)


@router.get("/agents/{agent_id}")
async def detail(s: S, agent_id: str) -> dict[str, Any]:
    agent = s.agents.get(agent_id)
    return {
        **agent,
        "stats": s.agents.stats(agent_id),
        "model": s.models.profile(f"agent:{agent_id}", _profile(agent)).model_dump(),
        "runs": s.missions.list(agent_id=agent_id, limit=30),
        "tasks": s.projects.tasks(agent_id=agent_id, open_only=True, limit=30),
        "calls": s.observer.tool_calls(agent_id=agent_id, limit=30),
    }


def _profile(agent: dict[str, Any]) -> Any:
    from ...core.settings import PartialProfile

    return PartialProfile.model_validate(agent["profile"])


@router.patch("/agents/{agent_id}")
async def update(s: S, agent_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return s.agents.update(agent_id, body)


@router.post("/agents/{agent_id}/reset")
async def reset(s: S, agent_id: str) -> dict[str, Any]:
    return s.agents.reset(agent_id)


@router.delete("/agents/{agent_id}", status_code=204)
async def delete(s: S, agent_id: str) -> None:
    s.agents.delete(agent_id)


@router.post("/agents/{agent_id}/assign", status_code=201)
async def assign(s: S, agent_id: str, body: Assignment) -> dict[str, Any]:
    return s.missions.assign(agent_id, body.task, **body.model_dump(exclude={"task"}))


@router.get("/tools")
async def tools(s: S) -> list[dict[str, Any]]:
    permissions, integrations = s.settings.permissions, s.settings.integrations
    users: dict[str, list[str]] = {}
    for agent in s.agents.list():
        for name in agent["tools"]:
            users.setdefault(name, []).append(agent["id"])
    return [
        {
            **tool.describe(),
            "mode": permissions.tools.get(tool.name) or permissions.levels[str(tool.level)],  # type: ignore[index]
            "available": not tool.integration or bool(getattr(integrations, tool.integration)),
            "agents": users.get(tool.name, []),
        }
        for tool in s.tools.all()
    ]
