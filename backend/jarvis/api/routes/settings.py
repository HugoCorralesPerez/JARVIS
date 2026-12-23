"""Ajustes, modelos e integraciones."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...core.errors import Denied, Invalid, Unavailable
from ...core.settings import PartialProfile
from ...llm.base import Message
from ...llm.gateway import INTERACTIVE
from ...tools.builtin.web import SEARCHERS, _searxng
from ...tools.registry import LEVEL_NAMES
from ..common import S

router = APIRouter()


@router.get("/settings", tags=["Ajustes"])
async def settings(s: S) -> dict[str, Any]:
    return {
        **s.settings.all(),
        "_info": {
            "levels": [{"level": k, "name": v, "always_ask": k in (2, 4)} for k, v in LEVEL_NAMES.items()],
            "external_configured": bool(s.config.external_base_url),
            "external_host": s.config.external_base_url,
            "data_dir": str(s.config.data_dir),
            "port": s.config.port,
        },
    }


@router.patch("/settings/{section}", tags=["Ajustes"])
async def update(s: S, section: str, body: dict[str, Any]) -> dict[str, Any]:
    if section == "permissions" and body.get("read_folders"):
        body["read_folders"] = [_folder(f, s.config.data_dir) for f in body["read_folders"]]
    return s.settings.update(section, body).model_dump()


def _folder(value: str, private: Path) -> str:
    """Carpeta de solo lectura para los agentes. Las que guardan claves o los datos de JARVIS no se pueden compartir."""
    path = Path(str(value)).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise Invalid(f"No existe la carpeta «{value}»")
    path, home = path.resolve(), Path.home().resolve()
    if path == home or home.is_relative_to(path):
        raise Invalid("Esa carpeta es demasiado amplia: elige una concreta")
    hidden = any(part.startswith(".") for part in path.parts)
    if hidden or path.is_relative_to(home / "Library") or path.is_relative_to(private) or private.is_relative_to(path):
        raise Invalid("Esa carpeta puede contener claves o datos privados: no se puede compartir con los agentes")
    return str(path)


# ── Modelos ──────────────────────────────────────────────────────────
class ModelName(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class Probe(BaseModel):
    profile: PartialProfile = PartialProfile()
    prompt: str = Field("Preséntate en una frase.", max_length=2000)


@router.get("/models", tags=["Modelos"])
async def models(s: S) -> dict[str, Any]:
    names = list(s.models.providers)
    health = await asyncio.gather(
        *(s.models.providers[n].health() for n in names if s.models.providers[n].local or s.settings.integrations.external_models)
    )
    reachable = [n for n in names if s.models.providers[n].local or s.settings.integrations.external_models]
    states = {n: asdict(h) for n, h in zip(reachable, health, strict=True)}
    installed = await s.models.providers["ollama"].models() if "ollama" in s.models.providers else []
    agents = s.agents.list()
    return {
        "providers": [
            {
                "name": n,
                "local": s.models.providers[n].local,
                **states.get(n, {"ok": False, "detail": "Desactivado: tus datos no salen del Mac", "version": ""}),
            }
            for n in names
        ],
        "installed": [asdict(m) for m in installed],
        "catalog": s.library.catalog({m.name for m in installed}),
        "downloads": list(s.library.progress.values()),
        "assignments": [
            *({"role": r, **s.models.profile(r).model_dump()} for r in ("planner", "auditor", "memory")),
            *(
                {
                    "role": f"agent:{a['id']}",
                    **s.models.profile(f"agent:{a['id']}", PartialProfile.model_validate(a["profile"])).model_dump(),
                }
                for a in agents
            ),
        ],
        "embedding": {"model": s.models.embedding_model, "ready": s.vectors.ready(s.models.embedding_model)},
    }


@router.post("/models/download", status_code=202, tags=["Modelos"])
async def download(s: S, body: ModelName) -> dict[str, Any]:
    return s.library.start(body.name)


@router.post("/models/download/cancel", status_code=204, tags=["Modelos"])
async def cancel_download(s: S, body: ModelName) -> None:
    s.library.cancel(body.name)


@router.post("/models/unload", status_code=204, tags=["Modelos"])
async def unload(s: S, body: ModelName) -> None:
    """Libera la memoria que ocupa. Se volverá a cargar solo cuando haga falta."""
    await s.models.providers["ollama"].unload(body.name)


@router.post("/models/test", tags=["Modelos"])
async def test(s: S, body: Probe) -> dict[str, Any]:
    done = await s.models.chat("test", [Message("user", body.prompt)], override=body.profile, priority=INTERACTIVE)
    seconds = max(0.001, (done.latency_ms - (done.first_token_ms or 0)) / 1000)
    return {**asdict(done), "tokens_per_second": round(done.completion_tokens / seconds, 1)}


# ── Integraciones ────────────────────────────────────────────────────
class SourceTest(BaseModel):
    source: str


@router.post("/integrations/web/test", tags=["Ajustes"])
async def test_source(s: S, body: SourceTest) -> dict[str, Any]:
    """Consulta real a una fuente, para comprobar que funciona."""
    integrations = s.settings.integrations
    if not integrations.web:
        raise Denied("La web está desactivada: actívala antes de probarla", code="integration_disabled")
    if body.source == "searxng":
        if not integrations.searxng_url:
            raise Invalid("Escribe antes la dirección de tu buscador SearXNG")
        hits = await _searxng(integrations.searxng_url, "inteligencia artificial", 3)
    elif body.source in SEARCHERS:
        hits = await SEARCHERS[body.source]("artificial intelligence", 3)
    else:
        raise Invalid("Esa fuente no existe")
    if not hits:
        raise Unavailable("La fuente ha respondido sin resultados")
    s.bus.emit("settings.source_tested", f"Fuente web comprobada: {body.source}", actor="user")
    return {"ok": True, "results": [{"title": t, "url": u} for t, u, _ in hits]}
