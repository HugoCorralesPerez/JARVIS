"""Bus de eventos: registro persistente, difusión a la interfaz y disparadores internos."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from .db import Database
from .redact import redact, redact_data
from .util import dumps, now_iso

log = logging.getLogger("jarvis.events")

# Automatizaciones que han provocado, en cadena, lo que está ocurriendo ahora. La heredan las tareas que lancen.
CHAIN: ContextVar[tuple[str, ...]] = ContextVar("jarvis_chain", default=())

LEVELS = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}


@dataclass(slots=True)
class Event:
    type: str
    message: str = ""
    category: str = "system"
    level: str = "info"
    actor: str = "system"
    data: dict[str, Any] = field(default_factory=dict)
    run_id: str | None = None
    project_id: str | None = None
    ts: str = field(default_factory=now_iso)
    id: int | None = None
    chain: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.__slots__}


class Subscription:
    """Cola acotada por cliente: si se queda atrás se le pide recargar, nunca frena al sistema."""

    def __init__(self, bus: EventBus, maxsize: int = 2000):
        self._bus = bus
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize)
        self.overflowed = False

    def push(self, event: Event) -> None:
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self.overflowed = True
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(Event("system.resync", "Cliente retrasado: hay que recargar el estado"))

    async def get(self) -> Event:
        return await self.queue.get()

    def close(self) -> None:
        self._bus._subscribers.discard(self)


class EventBus:
    def __init__(self, db: Database):
        self._db = db
        self._subscribers: set[Subscription] = set()
        self._listeners: list[Callable[[Event], None]] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> Subscription:
        subscription = Subscription(self)
        self._subscribers.add(subscription)
        return subscription

    def listen(self, listener: Callable[[Event], None]) -> None:
        """Escucha interna síncrona (p. ej. el motor de automatizaciones)."""
        self._listeners.append(listener)

    def emit(
        self,
        type: str,
        message: str = "",
        *,
        level: str = "info",
        actor: str = "system",
        data: dict[str, Any] | None = None,
        run_id: str | None = None,
        project_id: str | None = None,
        category: str | None = None,
        persist: bool = True,
    ) -> Event:
        event = Event(
            type=type,
            message=redact(message),
            category=category or type.split(".", 1)[0],
            level=level,
            actor=actor,
            data=redact_data(data or {}),
            run_id=run_id,
            project_id=project_id,
            chain=CHAIN.get(),
        )
        if persist:
            event.id = self._db.insert(
                "events",
                {
                    "ts": event.ts,
                    "type": event.type,
                    "category": event.category,
                    "level": event.level,
                    "actor": event.actor,
                    "message": event.message,
                    "data": dumps(event.data),
                    "run_id": event.run_id,
                    "project_id": event.project_id,
                },
            )
            log.log(LEVELS[level], "%s | %s", event.type, event.message or "-")
        self._dispatch(event)
        return event

    def _dispatch(self, event: Event) -> None:
        try:
            on_loop = self._loop is None or asyncio.get_running_loop() is self._loop
        except RuntimeError:
            on_loop = False
        if on_loop or self._loop is None:
            self._deliver(event)
        elif not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._deliver, event)

    def _deliver(self, event: Event) -> None:
        for subscription in tuple(self._subscribers):
            subscription.push(event)
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:
                log.exception("Fallo en un receptor interno de eventos (%s)", event.type)
