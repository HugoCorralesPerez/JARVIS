"""Ejecuta herramientas: valida, comprueba permisos, pide confirmación, limita el tiempo y lo registra."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ..core.db import Database
from ..core.errors import BudgetExceeded, JarvisError, RunCancelled, RunPaused, explain
from ..core.events import EventBus
from ..core.redact import redact, redact_data
from ..core.util import CLIPPED, clip, dumps, new_id, now_iso, one_line
from ..llm.base import ToolCall
from .approvals import ApprovalService, fingerprint
from .policy import Policy
from .registry import Tool, ToolContext, ToolRegistry

log = logging.getLogger("jarvis.tools")


@dataclass
class Outcome:
    status: str  # ok | error | denied
    text: str  # lo que lee el agente
    data: Any = None
    call_id: str = ""
    code: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


class ToolExecutor:
    def __init__(self, db: Database, bus: EventBus, registry: ToolRegistry, policy: Policy, approvals: ApprovalService):
        self._db = db
        self._bus = bus
        self._registry = registry
        self._policy = policy
        self._approvals = approvals

    async def execute(self, call: ToolCall, ctx: ToolContext) -> Outcome:
        try:
            tool = self._registry.get(call.name)
        except JarvisError as error:
            available = ", ".join(sorted(ctx.tools))
            return self._reject(call, ctx, 0, "error", f"{error.message}. Disponibles: {available}", error.code)

        try:
            params = tool.params.model_validate(call.arguments)
        except ValidationError as error:
            problems = "; ".join(p["message"] for p in explain(error.errors()[:5]))
            return self._reject(call, ctx, tool.level, "error", f"Parámetros no válidos: {problems}", "invalid_args")
        if CLIPPED in dumps(call.arguments):  # reescribía un archivo de memoria y lo guardaba con el hueco dentro
            look = "Léelo antes con files_read y e" if "files_read" in ctx.tools else "E"
            return self._reject(
                call,
                ctx,
                tool.level,
                "error",
                f"NO SE HA HECHO NADA: has copiado «{CLIPPED}», una marca que pone el programa donde falta texto. {look}scríbelo completo.",
                "clipped",
            )

        try:
            level = tool.dynamic_level(ctx, params) if tool.dynamic_level else tool.level
            decision = self._policy.decide(tool, level, ctx, params)
            if decision.mode == "deny":
                return self._reject(call, ctx, level, "denied", decision.reason, "denied")
            approval_id = None
            if decision.mode == "ask":
                approved, approval_id, note = await self._confirm(tool, level, decision.reason, params, ctx)
                if not approved:
                    text = "El usuario no ha autorizado esta acción." + (f" Motivo: {note}" if note else "")
                    return self._reject(
                        call, ctx, level, "denied", text + " No la repitas: busca otra vía o explícalo.", "user_denied", approval_id
                    )
        except JarvisError as error:
            return self._reject(call, ctx, tool.level, "error", error.message, error.code)
        except Exception as error:
            log.exception("Fallo inesperado al preparar %s", tool.name)
            return self._reject(call, ctx, tool.level, "error", f"No se pudo preparar: {type(error).__name__}: {error}", "internal")
        return await self._run(tool, level, params, call, ctx, approval_id)

    async def _confirm(self, tool: Tool, level: int, reason: str, params: Any, ctx: ToolContext) -> tuple[bool, str, str]:
        """Pregunta al usuario. Si lo mostrado cambia mientras decide, se vuelve a preguntar."""
        while True:
            preview = tool.preview(ctx, params) if tool.preview else {}
            if tool.target:
                preview["target"] = tool.target(params)
            args = params.model_dump()
            digest = fingerprint(tool.name, args, preview)
            approval = self._approvals.find(run_id=ctx.run_id, task_id=ctx.task_id, tool=tool.name, args_hash=digest)
            if approval is None:
                approval = self._approvals.request(
                    tool=tool.name,
                    level=level,
                    title=preview.get("title") or tool.title,
                    args=args,
                    args_hash=digest,
                    agent_id=ctx.agent_id,
                    run_id=ctx.run_id,
                    task_id=ctx.task_id,
                    automation_run_id=ctx.automation_run_id,
                    reason=reason,
                    preview=preview,
                    scopes=tool.scopes if ctx.run_id else ("once",),
                    project_id=ctx.project_id,
                )
            if approval["status"] == "pending":
                if ctx.on_wait:
                    ctx.on_wait(True)
                try:
                    approval = await self._approvals.wait(approval["id"])
                finally:
                    if ctx.on_wait:
                        ctx.on_wait(False)
            if approval["status"] != "approved":
                note = approval["note"] or ("caducó sin respuesta" if approval["status"] == "expired" else "")
                return False, approval["id"], note
            fresh = tool.preview(ctx, params) if tool.preview else {}
            if tool.target:
                fresh["target"] = tool.target(params)
            if fingerprint(tool.name, args, fresh) == digest:
                return True, approval["id"], ""
            log.info("La acción aprobada cambió antes de ejecutarse: se vuelve a preguntar (%s)", tool.name)

    async def _run(self, tool: Tool, level: int, params: Any, call: ToolCall, ctx: ToolContext, approval_id: str | None) -> Outcome:
        call_id = new_id("tc")
        args = redact_data(params.model_dump(exclude_none=True))
        self._db.insert(
            "tool_calls",
            {
                "id": call_id,
                "run_id": ctx.run_id,
                "task_id": ctx.task_id,
                "agent_id": ctx.agent_id,
                "tool": tool.name,
                "level": level,
                "args": dumps(args),
                "status": "running",
                "approval_id": approval_id,
                "created_at": now_iso(),
            },
        )
        self._bus.emit(
            "tool.started",
            tool.title,
            actor=ctx.agent_id,
            run_id=ctx.run_id,
            project_id=ctx.project_id,
            persist=False,
            data={"call_id": call_id, "tool": tool.name, "level": level, "args": args},
        )
        started = time.perf_counter()
        code = ""
        try:
            async with asyncio.timeout(tool.timeout_s):
                result = await tool.handler(ctx, params)
            status, text, data = "ok", result.text, result.data
        except asyncio.CancelledError:
            self._finish(call_id, tool, ctx, level, "interrupted", "", "Cancelado", started)
            raise
        except (RunPaused, RunCancelled, BudgetExceeded) as error:  # un encargo a otro agente que se detiene por orden tuya
            self._finish(call_id, tool, ctx, level, "interrupted", "", error.message, started)
            raise
        except TimeoutError:
            status, code, data = "error", "timeout", None
            text = f"La herramienta superó el límite de {tool.timeout_s:.0f} s y se detuvo"
        except JarvisError as error:
            status, code, data = "error", error.code, error.details
            text = error.message
        except Exception as error:
            log.exception("Fallo inesperado en %s", tool.name)
            status, code, data = "error", "internal", None
            text = f"Error interno en {tool.name}: {type(error).__name__}: {error}"
        self._finish(call_id, tool, ctx, level, status, text, text if status == "error" else None, started, data)
        return Outcome(status, clip(text, tool.max_chars), data, call_id, code)

    def _finish(
        self,
        call_id: str,
        tool: Tool,
        ctx: ToolContext,
        level: int,
        status: str,
        text: str,
        error: str | None,
        started: float,
        data: Any = None,
    ) -> None:
        elapsed = int((time.perf_counter() - started) * 1000)
        self._db.update(
            "tool_calls",
            call_id,
            {
                "status": status,
                "result": redact(clip(text, 20_000)) if status == "ok" else "",
                "error": redact(error[:2000]) if error else None,
                "duration_ms": elapsed,
            },
        )
        self._bus.emit(
            "tool.finished" if status == "ok" else "tool.failed",
            tool.title if status == "ok" else f"{tool.title}: {one_line(error or status, 300)}",
            level="info" if status == "ok" else "warning",
            actor=ctx.agent_id,
            run_id=ctx.run_id,
            project_id=ctx.project_id,
            category="tool",
            data={"call_id": call_id, "tool": tool.name, "level": level, "status": status, "duration_ms": elapsed},
        )

    def _reject(
        self, call: ToolCall, ctx: ToolContext, level: int, status: str, text: str, code: str, approval_id: str | None = None
    ) -> Outcome:
        """Intento que no llegó a ejecutarse. También se registra: un rechazo es información."""
        call_id = new_id("tc")
        self._db.insert(
            "tool_calls",
            {
                "id": call_id,
                "run_id": ctx.run_id,
                "task_id": ctx.task_id,
                "agent_id": ctx.agent_id,
                "tool": call.name[:80],
                "level": level,
                "args": dumps(redact_data(call.arguments)),
                "status": status,
                "error": redact(text),
                "approval_id": approval_id,
                "duration_ms": 0,
                "created_at": now_iso(),
            },
        )
        title = self._registry.get(call.name).title if call.name in self._registry else call.name[:80]
        self._bus.emit(
            "tool.denied" if status == "denied" else "tool.failed",
            f"No lo has autorizado: {title}" if code == "user_denied" else f"{title}: {one_line(text, 300)}",
            level="warning",
            actor=ctx.agent_id,
            run_id=ctx.run_id,
            project_id=ctx.project_id,
            category="tool",
            data={"call_id": call_id, "tool": call.name[:80], "level": level, "status": status, "code": code},
        )
        return Outcome(status, text, None, call_id, code)
