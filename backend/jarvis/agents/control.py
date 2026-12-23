"""Pausa, cancelación y presupuesto de una ejecución. Todo bucle de agente pasa por aquí en cada paso.

Pausar no deja nada congelado en memoria: detiene la ejecución en un punto seguro y su estado queda en disco,
de modo que reanudar tras una pausa y reanudar tras un reinicio son exactamente el mismo camino.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Any, TypeVar

from ..core.errors import BudgetExceeded, RunCancelled, RunPaused
from ..llm.base import Completion

T = TypeVar("T")


@dataclass
class Limits:
    llm_calls: int = 120
    tool_calls: int = 120
    tokens: int = 1_000_000
    minutes: float = 45

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Limits:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Usage:
    llm_calls: int = 0
    tool_calls: int = 0
    tokens: int = 0
    seconds: float = 0  # tiempo de cómputo: no cuenta la espera a que decidas algo

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Usage:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


LABELS = {"llm_calls": "llamadas al modelo", "tool_calls": "usos de herramientas", "tokens": "tokens", "minutes": "minutos de cómputo"}


class RunControl:
    def __init__(self, limits: Limits, usage: Usage | None = None, on_usage: Callable[[Usage], None] | None = None):
        self.limits = limits
        self.usage = usage or Usage()
        self._on_usage = on_usage
        self.turn: Callable[[], Awaitable[None]] | None = None  # espera su sitio entre las que trabajan a la vez
        self._hold = asyncio.Event()
        self._kill = asyncio.Event()

    # ── Órdenes ──────────────────────────────────────────────────────
    def pause(self) -> None:
        self._hold.set()

    def cancel(self) -> None:
        self._kill.set()

    @property
    def stopping(self) -> bool:
        return self._hold.is_set() or self._kill.is_set()

    # ── Consultas desde el bucle ─────────────────────────────────────
    def raise_if_stopped(self) -> None:
        if self._kill.is_set():
            raise RunCancelled("Cancelado por ti")
        if self._hold.is_set():
            raise RunPaused("Pausado por ti")

    def exhausted(self) -> list[str]:
        spent = {
            "llm_calls": self.usage.llm_calls,
            "tool_calls": self.usage.tool_calls,
            "tokens": self.usage.tokens,
            "minutes": self.usage.seconds / 60,
        }
        return [name for name, value in spent.items() if value >= getattr(self.limits, name)]

    async def checkpoint(self) -> None:
        self.raise_if_stopped()
        if over := self.exhausted():
            detail = ", ".join(f"{getattr(self.limits, name):g} {LABELS[name]}" for name in over)
            raise BudgetExceeded(f"Se ha alcanzado el límite de {detail}", details=asdict(self.usage))
        if self.turn:
            await self.turn()

    async def guard(self, work: Awaitable[T], interruptible: Callable[[], bool] = lambda: True) -> T:
        """Espera un trabajo largo sin dejar de atender órdenes.

        Cancelar lo corta siempre. Pausar solo corta lo que se puede repetir sin consecuencias (pensar o esperar
        tu respuesta); una herramienta ya en marcha termina antes de detenerse.
        """
        task = asyncio.ensure_future(work)
        kill, hold = asyncio.ensure_future(self._kill.wait()), asyncio.ensure_future(self._hold.wait())
        watch: set[asyncio.Future[Any]] = {task, kill, hold}
        try:
            while not task.done():
                await asyncio.wait(watch, return_when=asyncio.FIRST_COMPLETED)
                if task.done():
                    break
                if kill.done() or (hold.done() and interruptible()):
                    task.cancel()
                    await asyncio.wait({task})
                    self.raise_if_stopped()
                watch.discard(hold)
            return task.result()
        finally:
            kill.cancel()
            hold.cancel()
            if not task.done():
                task.cancel()
                await asyncio.wait({task})

    # ── Consumo ──────────────────────────────────────────────────────
    def charge(self, completion: Completion) -> None:
        self.usage.llm_calls += 1
        self.usage.tokens += completion.prompt_tokens + completion.completion_tokens
        self.usage.seconds += completion.latency_ms / 1000
        self._report()

    def charge_tool(self, duration_ms: int) -> None:
        self.usage.tool_calls += 1
        self.usage.seconds += duration_ms / 1000
        self._report()

    def _report(self) -> None:
        if self._on_usage:
            self._on_usage(self.usage)

    def snapshot(self) -> dict[str, Any]:
        return {**asdict(self.usage), "seconds": round(self.usage.seconds, 1)}
