"""Automatizaciones: flujos, ejecuciones y catálogo de piezas para el constructor visual."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...automations import graph as g
from ...automations.engine import AutomationIn
from ...automations.library import LIBRARY
from ...llm.base import inline_schema
from ..common import S

router = APIRouter(tags=["Automatizaciones"])


class Enable(BaseModel):
    authorize: list[str] = Field(default_factory=list, description="Nodos cuya acción exacta autorizas de antemano")


class RunNow(BaseModel):
    payload: dict[str, Any] | None = None


class Check(BaseModel):
    graph: g.Graph


class Draft(BaseModel):
    instruction: str = Field(min_length=8, max_length=4000)


@router.get("/automations")
async def automations(s: S) -> list[dict[str, Any]]:
    return s.automations.list()


@router.get("/automations/catalog")
async def catalog(s: S) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "type": key,
                "name": g.NAMES[key],
                "branches": list(g.BRANCHES.get(key, ("", "error") if key.startswith("action.") else ("",))),
                "schema": inline_schema(model.model_json_schema()),
            }
            for key, model in g.NODES.items()
        ],
        "events": [{"type": k, "name": v} for k, v in g.EVENTS.items()],
        "library": [{k: t[k] for k in ("id", "name", "description", "graph")} for t in LIBRARY],
    }


@router.post("/automations", status_code=201)
async def create(s: S, body: AutomationIn) -> dict[str, Any]:
    return s.automations.create(body)


@router.post("/automations/check")
async def check(s: S, body: Check) -> dict[str, Any]:
    return {"problems": s.automations.check(body.graph), "sensitive": s.automations.sensitive(body.graph)}


@router.post("/automations/draft", status_code=201)
async def draft(s: S, body: Draft) -> dict[str, Any]:
    return await s.automations.draft(body.instruction)


@router.post("/automations/library/{template_id}", status_code=201)
async def from_library(s: S, template_id: str) -> dict[str, Any]:
    return s.automations.create_from_library(template_id)


@router.get("/automations/{automation_id}")
async def detail(s: S, automation_id: str) -> dict[str, Any]:
    automation = s.automations.get(automation_id)
    graph = g.Graph.model_validate(automation["graph"])
    return {
        **automation,
        "problems": s.automations.check(graph),
        "sensitive": s.automations.sensitive(graph),
        "runs": s.automations.runs(automation_id, 30),
    }


@router.patch("/automations/{automation_id}")
async def update(s: S, automation_id: str, body: dict[str, Any]) -> dict[str, Any]:
    return s.automations.update(automation_id, body)


@router.delete("/automations/{automation_id}", status_code=204)
async def delete(s: S, automation_id: str) -> None:
    s.automations.delete(automation_id)


@router.post("/automations/{automation_id}/enable")
async def enable(s: S, automation_id: str, body: Enable) -> dict[str, Any]:
    return s.automations.enable(automation_id, body.authorize)


@router.post("/automations/{automation_id}/disable")
async def disable(s: S, automation_id: str) -> dict[str, Any]:
    return s.automations.disable(automation_id)


@router.post("/automations/{automation_id}/run", status_code=201)
async def run_now(s: S, automation_id: str, body: RunNow) -> dict[str, Any]:
    return s.automations.run_now(automation_id, body.payload)


@router.get("/automation-runs")
async def runs(s: S, automation_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    return s.automations.runs(automation_id, min(max(limit, 1), 200))


@router.get("/automation-runs/{run_id}")
async def run(s: S, run_id: str) -> dict[str, Any]:
    return s.automations.run(run_id)


@router.post("/automation-runs/{run_id}/cancel")
async def cancel(s: S, run_id: str) -> dict[str, Any]:
    return s.automations.cancel(run_id)


@router.post("/automation-runs/{run_id}/retry", status_code=201)
async def retry(s: S, run_id: str) -> dict[str, Any]:
    return s.automations.retry(run_id)
