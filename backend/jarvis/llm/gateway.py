"""Puerta única a los modelos: elige modelo por papel, reparte la GPU, reintenta y lo mide todo."""

from __future__ import annotations

import asyncio
import heapq
import itertools
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ..core.db import Database
from ..core.errors import Denied, JarvisError, ModelError, Unavailable, explain
from ..core.events import EventBus
from ..core.settings import PartialProfile, Profile, SettingsStore
from ..core.util import ago, now_iso
from .base import (
    Completion,
    Message,
    OnText,
    Provider,
    Request,
    ToolSpec,
    inline_schema,
    recover_tool_calls,
)

log = logging.getLogger("jarvis.llm")
T = TypeVar("T", bound=BaseModel)

# Menor número = pasa antes. Lo que espera una persona adelanta al trabajo de fondo.
INTERACTIVE, NORMAL, BACKGROUND = 0, 5, 9
MAX_CONTINUATIONS, MIN_ROOM = 2, 400


def looping(text: str) -> bool:
    """El modelo se ha quedado repitiendo lo mismo: seguir solo alargaría el bucle."""
    tail = text.strip()[-120:]
    return len(tail) == 120 and text.count(tail) >= 3


class PriorityGate:
    """Un turno por hueco de GPU. Con un solo Mac, dos generaciones a la vez van más lentas que en fila."""

    def __init__(self, slots: int = 1):
        self._free = slots
        self._order = itertools.count()
        self._waiting: list[tuple[int, int, asyncio.Future[None]]] = []

    @property
    def queued(self) -> int:
        return sum(1 for *_, future in self._waiting if not future.done())

    @asynccontextmanager
    async def slot(self, priority: int) -> AsyncIterator[None]:
        if self._free > 0 and not self.queued:
            self._free -= 1
        else:
            future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            heapq.heappush(self._waiting, (priority, next(self._order), future))
            try:
                await future
            except asyncio.CancelledError:
                if future.done() and not future.cancelled():
                    self._release()  # nos habían dado el turno justo al cancelar
                raise
        try:
            yield
        finally:
            self._release()

    def _release(self) -> None:
        while self._waiting:
            *_, future = heapq.heappop(self._waiting)
            if not future.done():
                future.set_result(None)
                return
        self._free += 1


def embed_text(model: str, text: str, query: bool) -> str:
    """Cada familia de modelos espera su propio prefijo; sin él la búsqueda pierde precisión."""
    if "embeddinggemma" in model:
        return f"task: search result | query: {text}" if query else f"title: none | text: {text}"
    if "nomic-embed" in model:
        return f"{'search_query' if query else 'search_document'}: {text}"
    if "qwen3-embedding" in model and query:
        return f"Instruct: Dada una consulta, recupera los pasajes relevantes\nQuery:{text}"
    return text


class ModelGateway:
    def __init__(self, db: Database, bus: EventBus, settings: SettingsStore, providers: dict[str, Provider]):
        self._db = db
        self._bus = bus
        self._settings = settings
        self.providers = providers
        self.gate = PriorityGate()

    # ── Resolución de modelo ─────────────────────────────────────────
    def profile(self, role: str, override: PartialProfile | None = None) -> Profile:
        """General → papel → agente: gana lo más específico."""
        models = self._settings.models
        merged = models.default.model_dump()
        for layer in (models.roles.get(role), override):
            if layer:
                merged.update(layer.model_dump(exclude_none=True))
        return Profile.model_validate(merged)

    def _provider(self, name: str) -> Provider:
        provider = self.providers.get(name)
        if provider is None:
            raise Unavailable(f"No existe el proveedor de modelos «{name}»")
        if not provider.local:
            integrations = self._settings.integrations
            if not integrations.external_models:
                raise Denied("Los modelos externos están desactivados: tus datos no salen del Mac", code="external_disabled")
            used = self._db.value(
                "SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) FROM model_calls WHERE provider = ? AND ts >= ?",
                (name, ago(hours=24)),
            )
            if used >= integrations.external_daily_tokens:
                raise Denied("Se ha alcanzado el límite diario de tokens externos", code="external_budget")
        return provider

    # ── Generación ───────────────────────────────────────────────────
    async def chat(
        self,
        role: str,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        schema: dict | None = None,
        on_text: OnText | None = None,
        run_id: str | None = None,
        override: PartialProfile | None = None,
        priority: int = NORMAL,
    ) -> Completion:
        profile = self.profile(role, override)
        done = await self._generate(role, profile, messages, tools, schema, on_text, run_id, priority)
        for _ in range(MAX_CONTINUATIONS):
            # Una respuesta que no cabe en un mensaje sigue donde se quedó: se le devuelve lo escrito para que lo continúe.
            room = profile.num_ctx - done.prompt_tokens - done.completion_tokens
            if schema or not done.unfinished or room < MIN_ROOM or looping(done.content):
                break
            rest = profile.model_copy(update={"max_tokens": min(profile.max_tokens, room)})
            more = await self._generate(role, rest, [*messages, Message("assistant", done.content)], tools, None, on_text, run_id, priority)
            done = replace(
                more,
                content=done.content + more.content,
                completion_tokens=done.completion_tokens + more.completion_tokens,
                prompt_tokens=done.prompt_tokens,
                latency_ms=done.latency_ms + more.latency_ms,
                first_token_ms=done.first_token_ms,
                load_ms=done.load_ms,
            )
        return done

    async def _generate(
        self,
        role: str,
        profile: Profile,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: dict | None,
        on_text: OnText | None,
        run_id: str | None,
        priority: int,
    ) -> Completion:
        try:
            return await self._attempt(role, profile, messages, tools, schema, on_text, run_id, priority)
        except Unavailable as error:
            fallback = self._settings.models.fallback_model
            if error.code != "model_missing" or not fallback or fallback == profile.model:
                raise
            self._bus.emit("model.fallback", f"{profile.model} no está descargado: se usa {fallback}", level="warning", run_id=run_id)
            profile = profile.model_copy(update={"model": fallback, "provider": "ollama"})
            return await self._attempt(role, profile, messages, tools, schema, on_text, run_id, priority)

    async def _attempt(
        self,
        role: str,
        profile: Profile,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        schema: dict | None,
        on_text: OnText | None,
        run_id: str | None,
        priority: int,
    ) -> Completion:
        provider = self._provider(profile.provider)
        request = Request(
            model=profile.model,
            messages=messages,
            tools=tools or [],
            schema=schema,
            temperature=profile.temperature,
            num_ctx=profile.num_ctx,
            max_tokens=profile.max_tokens,
            think=profile.think,
            keep_alive_s=self._settings.models.keep_alive_minutes * 60,
        )
        emitted = False

        def forward(text: str) -> None:
            nonlocal emitted
            emitted = True
            if on_text:
                on_text(text)

        for attempt in range(2):
            async with self.gate.slot(priority):
                self._bus.emit("model.busy", data={"model": profile.model, "role": role}, run_id=run_id, persist=False)
                try:
                    async with asyncio.timeout(self._settings.models.request_timeout_s):
                        completion = await provider.complete(request, forward)
                    break
                except asyncio.CancelledError:
                    self._record(provider.name, profile.model, role, run_id, status="cancelled")
                    raise
                except TimeoutError:
                    self._record(provider.name, profile.model, role, run_id, status="error", error="timeout")
                    raise ModelError(f"El modelo no terminó en {self._settings.models.request_timeout_s} s", code="model_timeout") from None
                except JarvisError as error:
                    self._record(provider.name, profile.model, role, run_id, status="error", error=error.message)
                    # Solo se reintenta lo transitorio, y nunca si el usuario ya ha visto parte del texto.
                    if attempt or emitted or error.code not in ("model_connection", "model_error"):
                        raise
                    log.warning("Reintento tras fallo del modelo: %s", error.message)
                finally:
                    self._bus.emit("model.idle", run_id=run_id, persist=False)
            await asyncio.sleep(1)

        if tools and not completion.tool_calls and completion.content:
            completion.content, completion.tool_calls = recover_tool_calls(completion.content, {t.name for t in tools})
        self._record(provider.name, profile.model, role, run_id, completion=completion)
        return completion

    async def structured(
        self,
        role: str,
        messages: list[Message],
        shape: type[T],
        *,
        run_id: str | None = None,
        override: PartialProfile | None = None,
        priority: int = NORMAL,
        repairs: int = 2,
        on_completion: Callable[[Completion], None] | None = None,
    ) -> T:
        """Respuesta que cumple un esquema. Si no valida, se le devuelve el error al modelo para que corrija."""
        schema = inline_schema(shape.model_json_schema())
        conversation = list(messages)
        problem = ""
        for _ in range(repairs + 1):
            completion = await self.chat(role, conversation, schema=schema, run_id=run_id, override=override, priority=priority)
            if on_completion:
                on_completion(completion)
            raw = completion.content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                return shape.model_validate_json(raw)
            except ValidationError as error:
                problem = "; ".join(p["message"] for p in explain(error.errors()[:6]))
                if completion.truncated:
                    problem += " (la respuesta se cortó: sé más breve)"
            conversation = [
                *messages,
                Message("assistant", raw[:4000]),
                Message(
                    "user",
                    f"Ese JSON no es válido: {problem}. Devuelve solo el JSON completo y corregido, "
                    "como si fuera el primero: que ninguno de sus textos hable de esta corrección.",
                ),
            ]
        raise ModelError(f"El modelo no consiguió dar una respuesta válida: {problem}", code="invalid_model_output")

    # ── Vectores ─────────────────────────────────────────────────────
    @property
    def embedding_model(self) -> str:
        return self._settings.models.embedding_model

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        model = self.embedding_model
        provider = self._provider("ollama")
        return await provider.embed(model, [embed_text(model, t, query) for t in texts])

    # ── Medición ─────────────────────────────────────────────────────
    def _record(
        self,
        provider: str,
        model: str,
        role: str,
        run_id: str | None,
        *,
        completion: Completion | None = None,
        status: str = "ok",
        error: str | None = None,
    ) -> None:
        done = completion or Completion()
        self._db.insert(
            "model_calls",
            {
                "ts": now_iso(),
                "provider": provider,
                "model": model,
                "role": role,
                "run_id": run_id,
                "prompt_tokens": done.prompt_tokens,
                "completion_tokens": done.completion_tokens,
                "latency_ms": done.latency_ms,
                "first_token_ms": done.first_token_ms,
                "load_ms": done.load_ms,
                "status": status,
                "error": error,
            },
        )
        self._bus.emit(
            "model.call",
            persist=False,
            run_id=run_id,
            data={
                "model": model,
                "role": role,
                "status": status,
                "latency_ms": done.latency_ms,
                "prompt_tokens": done.prompt_tokens,
                "completion_tokens": done.completion_tokens,
            },
        )
