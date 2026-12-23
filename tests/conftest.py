"""Base de las pruebas: un JARVIS completo y real sobre una carpeta temporal.

Lo único sustituido es el modelo de lenguaje: `ScriptedProvider` responde lo que cada prueba le dicta, así que
todo lo demás (base de datos, permisos, herramientas, entorno aislado, orquestador) es el código de producción.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import re
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from jarvis.bootstrap import Lifecycle, build
from jarvis.core.config import Config
from jarvis.core.services import Services
from jarvis.core.util import strip_accents
from jarvis.llm.base import Completion, Health, ModelInfo, OnText, Provider, Request, ToolCall
from jarvis.tools.registry import ToolContext
from jarvis.tools.workspace import Workspace

Reply = str | dict | Completion | Exception | ToolCall | list[ToolCall] | Callable[[Request], Any]


def call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(name, arguments)


class ScriptedProvider(Provider):
    """Modelo de prueba: reglas por tipo de petición y, dentro de cada una, respuestas en orden (la última se repite)."""

    name = "ollama"

    def __init__(self) -> None:
        self.requests: list[Request] = []
        self.rules: list[tuple[Callable[[Request], bool], list[Reply]]] = []
        self.embeddings = True
        self.delay = 0.0

    def on(self, match: str | Callable[[Request], bool], *replies: Reply) -> None:
        """`match`: texto que aparece en el mensaje de sistema, o un predicado. Lo último registrado tiene preferencia."""
        predicate = (lambda r, text=match: text in r.messages[0].content) if isinstance(match, str) else match
        self.rules.insert(0, (predicate, list(replies)))

    def wants(self, field: str, *replies: Reply) -> None:
        """Respuestas para las peticiones cuyo esquema incluye ese campo (plan, auditoría, extracción…)."""
        self.on(lambda r: bool(r.schema) and field in r.schema.get("properties", {}), *replies)

    async def complete(self, request: Request, on_text: OnText | None = None) -> Completion:
        self.requests.append(dataclasses.replace(request, messages=list(request.messages)))
        if self.delay:
            await asyncio.sleep(self.delay)
        for predicate, replies in self.rules:
            if predicate(request):
                reply = replies.pop(0) if len(replies) > 1 else replies[0]
                break
        else:
            if not request.schema:
                reply = "Hecho."
            else:
                raise AssertionError(f"Sin guion para: {sorted(request.schema['properties'])}")
        if callable(reply) and not isinstance(reply, (ToolCall, Completion)):
            reply = reply(request)
            if asyncio.iscoroutine(reply):
                reply = await reply
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, ToolCall):
            reply = [reply]
        if isinstance(reply, list):
            done = Completion(tool_calls=[ToolCall(c.name, dict(c.arguments)) for c in reply])
        elif isinstance(reply, Completion):
            done = dataclasses.replace(reply)
        else:
            done = Completion(content=reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False))
        if done.content and on_text and not request.schema:
            for piece in re.findall(r"\s*\S+\s*", done.content):
                on_text(piece)
        done.model, done.provider = request.model, self.name
        done.prompt_tokens, done.completion_tokens, done.latency_ms = done.prompt_tokens or 100, done.completion_tokens or 20, 5
        return done

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        if not self.embeddings:
            from jarvis.core.errors import Unavailable

            raise Unavailable("Sin modelo de búsqueda", code="model_missing")
        return [vector(t) for t in texts]

    async def models(self) -> list[ModelInfo]:
        return [ModelInfo("qwen3.5:4b-q4_K_M", 3_320_000_000, "4B", "Q4_K_M", ["completion", "tools"], True, 4_000_000_000)]

    async def health(self) -> Health:
        return Health(True, "Prueba", "0")


def vector(text: str) -> list[float]:
    """Parecido por palabras compartidas: basta para comprobar la mecánica de la búsqueda semántica."""
    text = re.sub(r"^(task: search result \| query: |title: none \| text: )", "", text)
    values = [0.0] * 256
    for word in re.findall(r"[a-z0-9]+", strip_accents(text).lower()):
        if len(word) > 2:
            digest = hashlib.md5(word[:6].encode()).digest()
            values[digest[0]] += 1.0
            values[digest[1]] += 0.5
    norm = sum(v * v for v in values) ** 0.5 or 1.0
    return [v / norm for v in values]


PLAN_FIELD, AUDIT_FIELD, MEMORY_FIELD = "success_criteria", "approved", "memories"
APPROVED = {"approved": True, "points": [{"asked": "Lo pedido", "found": "Está", "met": True}], "issues": [], "corrections": ""}


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return dataclasses.replace(Config.load({}), data_dir=tmp_path / "data", manage_ollama=False, external_base_url="", external_api_key="", background_jobs=False)


@pytest.fixture
def model() -> ScriptedProvider:
    provider = ScriptedProvider()
    provider.wants("title", {"title": "Conversación de prueba"})
    provider.wants(AUDIT_FIELD, APPROVED)
    provider.wants(MEMORY_FIELD, {"memories": []})
    return provider


@pytest.fixture
async def jarvis(config: Config, model: ScriptedProvider) -> AsyncIterator[Services]:
    services = build(config, {"ollama": model})
    lifecycle = Lifecycle(services)
    await lifecycle.start()
    yield services
    await lifecycle.stop()


async def until(condition: Callable[[], Any], timeout: float = 10, what: str = "la condición") -> Any:
    """Espera a que algo ocurra de verdad, sin pausas fijas."""
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        if value := condition():
            return value
        await asyncio.sleep(0.01)
    raise AssertionError(f"No se cumplió {what} en {timeout} s")


async def approval(services: Services, timeout: float = 10) -> dict[str, Any]:
    return (await until(lambda: services.approvals.list("pending"), timeout, "que se pidiera autorización"))[0]


def context(services: Services, agent: str = "coder", *, tools: list[str] | None = None, level: int | None = None, **extra: Any) -> ToolContext:
    """Contexto de herramienta de un agente real, con un espacio de trabajo propio."""
    who = services.agents.get(agent)
    root = extra.pop("root", services.config.workspaces_dir / "prueba")
    return ToolContext(
        services=services, agent_id=agent, tools=frozenset(tools if tools is not None else who["tools"]), max_level=who["max_level"] if level is None else level,
        workspace=Workspace(root, services.settings.permissions.read_folders, services.config.data_dir), **extra)


def run_row(services: Services, kind: str = "agent") -> str:
    """Ejecución mínima en la base de datos, para probar herramientas que pertenecen a una."""
    from jarvis.core.util import new_id, now_iso

    run_id = new_id("run")
    services.db.insert("runs", {"id": run_id, "kind": kind, "goal": "Prueba", "status": "running", "created_at": now_iso(), "updated_at": now_iso()})
    return run_id
