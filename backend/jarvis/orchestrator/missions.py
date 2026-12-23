"""Ejecución duradera de objetivos: planificar, repartir, supervisar, auditar, corregir y presentar.

Todo el estado vive en la base de datos. Pausar, agotar el presupuesto o reiniciar el Mac dejan la misión en un
punto desde el que `resume` continúa sin repetir lo ya hecho.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterable
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..agents.control import Limits, RunControl, Usage
from ..agents.runner import without_name
from ..core.errors import BudgetExceeded, Conflict, Invalid, JarvisError, NotFound, RunCancelled, RunPaused, Unavailable
from ..core.util import clip, dumps, loads, new_id, now_iso, one_line, plain
from ..llm.base import Message, ToolCall
from ..tools.approvals import fingerprint
from ..tools.javascript import broken
from ..tools.registry import NO_SOURCES, SourceRegistry, unsourced
from ..tools.workspace import Workspace
from . import prompts
from .plan import (
    ANSWER,
    DATA,
    TESTS,
    Audit,
    MissionPlan,
    MissionTask,
    Recovery,
    as_document,
    attainable,
    code_of,
    expected_files,
    plan_shape,
    recovery_shape,
    requested_files,
    verify,
    writes,
)

if TYPE_CHECKING:
    from ..core.services import Services

log = logging.getLogger("jarvis.missions")

ACTIVE = ("queued", "planning", "awaiting_plan", "running", "waiting_approval")
AT_ONCE = 2
PATIENT = ("queued", "awaiting_plan", "waiting_approval")  # no estaban trabajando: esperaban turno o tu respuesta
FINAL = ("completed", "failed", "cancelled")
JSON_FIELDS: dict[str, Any] = {"options": {}, "plan": None, "budget": {}, "usage": {}, "audit": None}
RETRY_WAITS = (3, 10, 30)
NO_STEPS = "Agotó sus pasos antes de terminar"
RUNNERS = frozenset({"tests_run", "script_run", "code_run", "shell_run"})  # con lo que se demuestra que un programa funciona

# Si el planificador falla, se elige agente por el vocabulario del encargo.
HINTS = (
    ("coder", ("código", "programa", "script", "función", "app", "web", "bug", "python", "javascript", "pruebas")),
    ("analyst", ("csv", "excel", "datos", "gráfic", "estadístic", "tabla", "ventas", "métrica")),
    ("strategist", ("plan", "estrategia", "prioridad", "riesgo", "hoja de ruta", "lanzamiento")),
    ("manager", ("tareas", "proyecto", "plazo", "seguimiento")),
)


REVIEW = re.compile(r"(?i)\b(?:revis|audit|comprueb|comprob|verifi|contrast|valid|corrig|correg)")


Rows = list[dict[str, Any]]
Strings = list[str]


def _text(run: dict[str, Any]) -> str:
    return run["title"] or one_line(run["goal"], 80)


class MissionService:
    def __init__(self, services: Services):
        self._s = services
        self._db = services.db
        self._bus = services.bus
        self._controls: dict[str, RunControl] = {}
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self._waiting: dict[str, int] = {}
        self._working: set[str] = set()
        self._place = asyncio.Event()  # alguna ha dejado su sitio

    # ── Alta ─────────────────────────────────────────────────────────
    def create(
        self,
        goal: str,
        *,
        title: str = "",
        project_id: str | None = None,
        project_task_id: str | None = None,
        conversation_id: str | None = None,
        automation_run_id: str | None = None,
        documents: list[str] | None = None,
        options: dict[str, Any] | None = None,
        plan: MissionPlan | None = None,
        kind: str = "mission",
        agent_id: str = "jarvis",
        actor: str = "user",
    ) -> dict[str, Any]:
        goal = goal.strip()
        if len(goal) < 5:
            raise Invalid("Describe el objetivo con un poco más de detalle")
        autonomy = self._s.settings.autonomy
        if project_id:
            self._s.projects.get(project_id)
        chosen = {
            "review_plan": autonomy.review_plan,
            "audit": autonomy.audit_tasks,
            "max_attempts": autonomy.max_attempts,
            "max_parallel": autonomy.max_parallel,
            **(options or {}),
            "documents": documents or [],
            "actor": actor,
        }
        budget = asdict(Limits(autonomy.max_llm_calls, autonomy.max_tool_calls, autonomy.max_tokens, autonomy.max_minutes))
        budget.update({k: v for k, v in chosen.pop("limits", {}).items() if k in budget and v})
        run_id, now = new_id("run"), now_iso()
        root = self._s.projects.workspace(project_id) if project_id else self._s.config.workspaces_dir / "misiones" / run_id
        root.mkdir(parents=True, exist_ok=True)
        self._db.insert(
            "runs",
            {
                "id": run_id,
                "kind": kind,
                "title": title or one_line(goal, 80),
                "goal": goal,
                "agent_id": agent_id,
                "status": "queued",
                "project_id": project_id,
                "project_task_id": project_task_id,
                "conversation_id": conversation_id,
                "automation_run_id": automation_run_id,
                "options": dumps(chosen),
                "budget": dumps(budget),
                "usage": dumps(asdict(Usage())),
                "workspace": str(root.relative_to(self._s.config.workspaces_dir)),
                "created_at": now,
                "updated_at": now,
            },
        )
        if plan:
            self._store_plan(run_id, plan)
        for document_id in documents or []:
            self._s.knowledge.stage(document_id, root / "entrada")
        self._bus.emit(
            "run.created",
            f"{'Misión' if kind == 'mission' else 'Encargo'}: {title or one_line(goal, 100)}",
            actor=actor,
            run_id=run_id,
            project_id=project_id,
            data={"kind": kind, "agent_id": agent_id},
        )
        self._launch(run_id)
        return self.get(run_id)

    def assign(
        self, agent_id: str, task: str, *, title: str = "", deliverable: str = "", audit: bool | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        """Encargo directo a un agente: sin planificador, pero con los mismos controles, registro y auditoría."""
        agent = self._s.agents.usable(agent_id)
        options = {**kwargs.pop("options", {}), "review_plan": False}
        if audit is not None:
            options["audit"] = audit
        plan = MissionPlan(
            summary=f"Encargo directo a {agent['name']}",
            success_criteria=["Cumple lo que pide el encargo"],
            tasks=[
                MissionTask(
                    title=title or one_line(task, 80),
                    agent=agent_id,
                    instructions=task.ljust(15),
                    depends_on=[],
                    deliverable=deliverable or "Una respuesta completa al encargo",
                )
            ],
        )
        return self.create(task, title=title, plan=plan, kind="agent", agent_id=agent_id, options=options, **kwargs)

    def _store_plan(self, run_id: str, plan: MissionPlan) -> None:
        with self._db.tx():
            self._db.execute("DELETE FROM run_tasks WHERE run_id = ?", (run_id,))
            for number, task in enumerate(plan.tasks, 1):
                self._db.insert(
                    "run_tasks",
                    {
                        "id": new_id("rt"),
                        "run_id": run_id,
                        "key": f"t{number}",
                        "seq": number,
                        "title": task.title,
                        "instructions": task.instructions.strip(),
                        "deliverable": task.deliverable,
                        "agent_id": task.agent,
                        "depends_on": dumps([f"t{d}" for d in task.depends_on]),
                    },
                )
            self._db.update("runs", run_id, {"plan": dumps(plan.model_dump()), "updated_at": now_iso()})
        self._bus.emit("run.plan", persist=False, run_id=run_id, data={"tasks": len(plan.tasks)})

    # ── Consulta ─────────────────────────────────────────────────────
    @staticmethod
    def _present(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, **{k: loads(row[k], d) for k, d in JSON_FIELDS.items()}}

    def get(self, run_id: str) -> dict[str, Any]:
        row = self._db.one(
            "SELECT r.*, p.name AS project_name FROM runs r LEFT JOIN projects p ON p.id = r.project_id WHERE r.id = ?", (run_id,)
        )
        if not row:
            raise NotFound("Esa misión no existe")
        return self._present(row)

    def tasks(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._db.all("SELECT * FROM run_tasks WHERE run_id = ? ORDER BY seq", (run_id,))
        return [{**r, "depends_on": loads(r["depends_on"], []), "audit": loads(r["audit"])} for r in rows]

    def detail(self, run_id: str) -> dict[str, Any]:
        run = self.get(run_id)
        steps = self._db.all("SELECT * FROM run_steps WHERE run_id = ? ORDER BY id DESC LIMIT 400", (run_id,))
        return {
            **run,
            "tasks": [{k: v for k, v in t.items() if k != "state"} for t in self.tasks(run_id)],
            "messages": self._db.all("SELECT * FROM agent_messages WHERE run_id = ? ORDER BY id", (run_id,)),
            "steps": [{**s, "content": loads(s["content"], {})} for s in reversed(steps)],
            "artifacts": self._s.artifacts.list(run_id=run_id),
            "approvals": [a for a in self._s.approvals.list("pending") if a["run_id"] == run_id],
        }

    def list(
        self,
        *,
        status: str | None = None,
        project_id: str | None = None,
        agent_id: str | None = None,
        kinds: tuple[str, ...] = ("mission", "agent"),
        limit: int = 50,
    ) -> Rows:
        clauses, params = [f"r.kind IN ({','.join('?' * len(kinds))})"], [*kinds]
        if status == "active":
            clauses.append(f"r.status IN ({','.join('?' * len(ACTIVE))})")
            params += ACTIVE
        elif status:
            clauses.append("r.status = ?")
            params.append(status)
        if project_id:
            clauses.append("r.project_id = ?")
            params.append(project_id)
        if agent_id:
            clauses.append("(r.agent_id = ? OR EXISTS (SELECT 1 FROM run_tasks t WHERE t.run_id = r.id AND t.agent_id = ?))")
            params += [agent_id, agent_id]
        rows = self._db.all(
            f"SELECT r.*, p.name AS project_name, (SELECT COUNT(*) FROM run_tasks WHERE run_id = r.id) AS tasks_total, "
            f"(SELECT COUNT(*) FROM run_tasks WHERE run_id = r.id AND status = 'completed') AS tasks_done "
            f"FROM runs r LEFT JOIN projects p ON p.id = r.project_id WHERE {' AND '.join(clauses)} ORDER BY r.created_at DESC LIMIT ?",
            (*params, limit),
        )
        return [{k: v for k, v in self._present(r).items() if k != "result"} for r in rows]

    def control(self, run_id: str | None) -> RunControl | None:
        return self._controls.get(run_id or "")

    # ── Órdenes del usuario ──────────────────────────────────────────
    def pause(self, run_id: str) -> dict[str, Any]:
        run = self.get(run_id)
        if run["status"] not in ACTIVE:
            raise Conflict("Solo se puede pausar algo que esté en marcha")
        if control := self._controls.get(run_id):
            control.pause()
        return run

    def resume(self, run_id: str) -> dict[str, Any]:
        """Continúa donde se quedó. Si se paró por presupuesto, amplía el límite agotado en la misma cantidad inicial."""
        run = self.get(run_id)
        if run["status"] not in ("paused", "failed") or run_id in self._jobs:
            raise Conflict("Solo se puede reanudar algo que esté en pausa o que haya fallado")
        limits, usage = Limits.from_dict(run["budget"]), Usage.from_dict(run["usage"])
        exhausted = RunControl(limits, usage).exhausted()
        defaults = Limits(
            self._s.settings.autonomy.max_llm_calls,
            self._s.settings.autonomy.max_tool_calls,
            self._s.settings.autonomy.max_tokens,
            self._s.settings.autonomy.max_minutes,
        )
        for name in exhausted:
            setattr(limits, name, getattr(limits, name) + getattr(defaults, name))
        with self._db.tx():
            self._db.execute(
                "UPDATE run_tasks SET status = 'pending', error = NULL, attempts = CASE WHEN status = 'failed' THEN 0 ELSE attempts END, "
                "state = CASE WHEN status = 'failed' THEN 'null' ELSE state END WHERE run_id = ? AND status IN ('failed', 'skipped')",
                (run_id,),
            )
            self._db.update(
                "runs",
                run_id,
                {
                    "budget": dumps(asdict(limits)),
                    "status": "queued",
                    "status_reason": "",
                    "error": None,
                    "finished_at": None,
                    "updated_at": now_iso(),
                },
            )
        self._bus.emit(
            "run.resumed",
            f"Reanudado: {_text(run)}" + (" (límite ampliado)" if exhausted else ""),
            actor="user",
            run_id=run_id,
            project_id=run["project_id"],
        )
        self._launch(run_id)
        return self.get(run_id)

    def cancel(self, run_id: str) -> dict[str, Any]:
        run = self.get(run_id)
        if run["status"] in FINAL:
            raise Conflict("Ya había terminado")
        self._s.approvals.cancel_for(run_id=run_id)
        if control := self._controls.get(run_id):
            control.cancel()
        else:
            self._close(run_id, "cancelled", reason="Cancelado por ti")
        return self.get(run_id)

    def edit_plan(self, run_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        """El usuario ajusta el plan antes de aprobarlo. Lo que apruebe será exactamente lo que se ejecute."""
        run = self.get(run_id)
        if run["status"] != "awaiting_plan":
            raise Conflict("El plan solo se puede cambiar mientras espera tu visto bueno")
        shape = plan_shape({a["id"]: self._s.runner.offered(a) for a in self._s.agents.workers()})
        self._store_plan(run_id, MissionPlan.model_validate(shape.model_validate(plan).model_dump()))
        for approval in self._s.approvals.list("pending"):
            if approval["run_id"] == run_id and approval["kind"] == "plan":
                self._s.approvals.replace(approval["id"], **self._plan_request(self.get(run_id)))
        self._bus.emit("run.plan_edited", "Has modificado el plan", actor="user", run_id=run_id, category="decision")
        return self.get(run_id)

    def delete(self, run_id: str) -> None:
        run = self.get(run_id)
        if run_id in self._jobs:
            raise Conflict("Cancélala antes de borrarla")
        self._db.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        self._bus.emit("run.deleted", f"Misión eliminada: {_text(run)} (sus archivos siguen en el disco)", actor="user")

    async def wait(self, run_id: str) -> dict[str, Any]:
        """Espera a que la ejecución deje de estar activa (termine o quede en pausa)."""
        if job := self._jobs.get(run_id):
            await asyncio.shield(asyncio.wait({job}))
        return self.get(run_id)

    # ── Arranque y parada ────────────────────────────────────────────
    def recover(self) -> int:
        """Tras un reinicio: lo que esperaba turno o tu visto bueno sigue; lo que estaba a medias queda en pausa."""
        rows = self._db.all(f"SELECT id, status FROM runs WHERE kind <> 'chat' AND status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)
        automatic = self._s.settings.autonomy.resume_on_start
        paused = 0
        for row in rows:
            self._db.execute(
                "UPDATE run_tasks SET status = 'pending' WHERE run_id = ? AND status IN ('running', 'waiting_approval')", (row["id"],)
            )
            if automatic or row["status"] in PATIENT:
                self._launch(row["id"])
            else:
                paused += 1
                self._set(row["id"], "paused", "JARVIS se cerró mientras trabajaba. Puedes reanudarla: seguirá donde estaba")
        if paused:
            self._s.notifier.send(
                "Trabajo interrumpido",
                f"{paused} {'misión quedó' if paused == 1 else 'misiones quedaron'} en pausa al cerrarse JARVIS",
                level="warning",
                link="/activity?view=runs",
            )
        return len(rows)

    async def stop(self) -> None:
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.wait(jobs, timeout=15)

    def _save_state(self, task_id: str, state: dict[str, Any]) -> None:
        self._db.update("run_tasks", task_id, {"state": dumps(state)})

    def _launch(self, run_id: str) -> None:
        run = self.get(run_id)
        control = RunControl(Limits.from_dict(run["budget"]), Usage.from_dict(run["usage"]), lambda usage: self._usage(run_id, usage))
        self._controls[run_id] = control
        job = asyncio.get_running_loop().create_task(self._supervise(run_id, control), name=f"run:{run_id}")
        self._jobs[run_id] = job

    def _usage(self, run_id: str, usage: Usage) -> None:
        snapshot = {**asdict(usage), "seconds": round(usage.seconds, 1)}
        self._db.update("runs", run_id, {"usage": dumps(snapshot), "updated_at": now_iso()})
        self._bus.emit("run.usage", persist=False, run_id=run_id, data=snapshot)

    def _set(self, run_id: str, status: str, reason: str = "", **changes: Any) -> None:
        self._db.update("runs", run_id, {"status": status, "status_reason": reason, "updated_at": now_iso(), **changes})
        self._bus.emit("run.status", persist=False, run_id=run_id, data={"status": status, "reason": reason})

    async def _supervise(self, run_id: str, control: RunControl) -> None:
        control.turn = lambda: self._enter(run_id, control)
        try:
            await self._enter(run_id, control)
            await self._execute(run_id, control)
        except RunCancelled as error:
            self._close(run_id, "cancelled", reason=error.message)
        except (RunPaused, BudgetExceeded, Unavailable) as error:
            self._suspend(run_id, error.message, quiet=isinstance(error, RunPaused))
        except asyncio.CancelledError:
            if self.get(run_id)["status"] not in PATIENT:  # esas vuelven a su sitio solas al arrancar
                self._suspend(run_id, "JARVIS se cerró mientras trabajaba. Puedes reanudarla: seguirá donde estaba", quiet=True)
            raise
        except JarvisError as error:
            self._close(run_id, "failed", reason=error.message)
        except Exception as error:
            log.exception("Fallo inesperado en %s", run_id)
            self._close(run_id, "failed", reason=f"Error interno: {type(error).__name__}: {error}")
        finally:
            self._leave(run_id)
            self._controls.pop(run_id, None)
            self._jobs.pop(run_id, None)
            self._waiting.pop(run_id, None)
            self._bus.emit("run.idle", persist=False, run_id=run_id)

    async def _enter(self, run_id: str, control: RunControl) -> None:
        """Trabajan pocas a la vez, porque comparten el modelo. La que espera una respuesta tuya deja su sitio a las demás."""
        before = ""
        while run_id not in self._working and len(self._working) >= AT_ONCE:
            if not before:
                before = self.get(run_id)["status"]
                self._set(run_id, "queued", f"Espera su turno: ya hay {AT_ONCE} trabajos en marcha")
            self._place.clear()
            await control.guard(self._place.wait())
        self._working.add(run_id)
        self._s.awake.hold(run_id)
        if before:
            self._set(run_id, before)

    def _leave(self, run_id: str) -> None:
        self._working.discard(run_id)
        self._s.awake.release(run_id)
        self._place.set()

    def _busy(self, run_id: str) -> bool:
        """¿Hay algún agente trabajando, o todo lo que queda espera tu respuesta?"""
        return self._db.one("SELECT 1 FROM run_tasks WHERE run_id = ? AND status IN ('running', 'auditing')", (run_id,)) is not None

    def _suspend(self, run_id: str, reason: str, *, quiet: bool) -> None:
        self._db.execute(
            "UPDATE run_tasks SET status = 'pending' WHERE run_id = ? AND status IN ('running', 'waiting_approval')", (run_id,)
        )
        self._set(run_id, "paused", reason)
        run = self.get(run_id)
        self._bus.emit(
            "run.paused",
            f"En pausa: {_text(run)}. {reason}",
            level="info" if quiet else "warning",
            run_id=run_id,
            project_id=run["project_id"],
        )
        if not quiet:
            self._s.notifier.send(f"En pausa: {_text(run)}", reason, level="warning", link=f"/activity/{run_id}")

    # ── Fases ────────────────────────────────────────────────────────
    async def _execute(self, run_id: str, control: RunControl) -> None:
        run = self.get(run_id)
        if not run["started_at"]:
            self._db.update("runs", run_id, {"started_at": now_iso()})
        if not run["plan"]:
            self._set(run_id, "planning")
            await self._plan(run, control)
        if run["options"]["review_plan"]:
            await self._review_plan(run_id, control)
        self._set(run_id, "running")
        failed = await self._work(run_id, control)
        await self._conclude(run_id, control, failed)

    def _context(
        self, run: dict[str, Any], agent: dict[str, Any], tools: Strings, sources: SourceRegistry, task_id: str | None = None
    ) -> Any:
        return self._s.runner.context(
            self._s,
            agent,
            tools,
            workspace=self._workspace(run),
            run_id=run["id"],
            task_id=task_id,
            project_id=run["project_id"],
            conversation_id=run["conversation_id"],
            sources=sources,
        )

    def _workspace(self, run: dict[str, Any]) -> Workspace:
        return Workspace(
            self._s.config.workspaces_dir / run["workspace"], self._s.settings.permissions.read_folders, self._s.config.data_dir
        )

    def _note(
        self, run_id: str, type: str, title: str, content: dict[str, Any], agent_id: str = "jarvis", task_id: str | None = None
    ) -> None:
        self._s.runner.record(run_id, task_id, agent_id, type, title, content)

    async def _plan(self, run: dict[str, Any], control: RunControl, feedback: str = "") -> None:
        # El Auditor ya revisa cada resultado: solo entra en el plan si lo que se pide es precisamente revisar algo.
        agents = [a for a in self._s.agents.workers() if a["id"] != "auditor" or REVIEW.search(run["goal"])] or self._s.agents.workers()
        offered = {a["id"]: self._s.runner.offered(a) for a in agents}
        known = [f"- {m['content']}" for m in await self._s.memory.context(run["goal"], run["project_id"])]
        request = [f"OBJETIVO\n{run['goal']}"]
        if run["project_id"]:
            project = self._s.projects.get(run["project_id"])
            request.append(f"PROYECTO\n{project['name']}: {project['description']}")
        if known:
            request.append("LO QUE SABES DEL USUARIO\n" + "\n".join(known))
        if documents := self._s.knowledge.list()[:15]:
            request.append("DOCUMENTOS EN LA BASE DE CONOCIMIENTO\n" + ", ".join(d["title"] for d in documents))
        if files := self._workspace(run).listing(30):
            request.append("ARCHIVOS EN EL ESPACIO DE TRABAJO\n" + ", ".join(files))
        wanted = self._wanted(run)
        if feedback:
            request.append(f"EL USUARIO RECHAZÓ EL PLAN ANTERIOR Y PIDE\n{feedback}\n\nPLAN ANTERIOR\n{dumps(run['plan'])[:3000]}")
        messages = [Message("system", prompts.PLANNER.format(team=prompts.team(agents, offered))), Message("user", "\n\n".join(request))]
        try:
            # Con internet se pueden reunir cifras de verdad; sin él, solo valen los archivos de datos que ya haya.
            data = self._s.settings.integrations.web or any(DATA.search(name) for name in [*files, *(d["filename"] for d in documents)])
            shape = plan_shape(offered, wanted, run["goal"], data)
            plan = MissionPlan.model_validate(
                (
                    await control.guard(
                        self._s.models.structured("planner", messages, shape, run_id=run["id"], on_completion=control.charge)
                    )
                ).model_dump()
            )
            self._note(
                run["id"],
                "decision",
                f"Plan de {len(plan.tasks)} {'tarea' if len(plan.tasks) == 1 else 'tareas'}",
                {"summary": plan.summary, "tasks": [f"{t.title} → {t.agent}" for t in plan.tasks]},
            )
        except Unavailable:
            raise
        except JarvisError as error:
            if isinstance(error, (RunPaused, RunCancelled)):
                raise
            plan = self._fallback(run["goal"], {a["id"] for a in agents}, wanted)
            self._note(
                run["id"],
                "decision",
                "Plan simplificado",
                {
                    "reason": f"No se pudo planificar en varias tareas: {error.message}",
                    "tasks": [f"{t.title} → {t.agent}" for t in plan.tasks],
                },
            )
        self._store_plan(run["id"], plan)

    def _wanted(self, run: dict[str, Any]) -> Strings:
        """Archivos que se han pedido por su nombre y que todavía no existen."""
        there = {f.name for f in self._workspace(run).files()} | {d["filename"] for d in self._s.knowledge.list()}
        return [name for name in requested_files(run["goal"]) if Path(name).name not in there]

    @staticmethod
    def _fallback(goal: str, available: set[str], wanted: Strings) -> MissionPlan:
        text = goal.lower()
        scores = {agent: sum(word in text for word in words) for agent, words in HINTS if agent in available}
        best = max(scores, key=lambda k: scores[k], default="")
        agent = best if best and scores[best] else "researcher" if "researcher" in available else sorted(available)[0]
        return MissionPlan(
            summary="Una sola tarea con el objetivo completo",
            success_criteria=["Responde por completo al objetivo"],
            tasks=[
                MissionTask(
                    title=one_line(goal, 80),
                    agent=agent,
                    instructions=clip(goal, 2400).ljust(15),
                    depends_on=[],
                    deliverable=" y ".join(wanted) or "Una respuesta completa al objetivo",
                )
            ],
        )

    def _plan_request(self, run: dict[str, Any]) -> dict[str, Any]:
        return {
            "title": f"Plan: {run['title']}",
            "args": {"goal": run["goal"]},
            "args_hash": fingerprint(run["id"], run["plan"]),
            "preview": {"plan": run["plan"]},
        }

    async def _review_plan(self, run_id: str, control: RunControl) -> None:
        """Nada se ejecuta hasta que apruebas el plan. Si lo rechazas con un comentario, se rehace con él."""
        while True:
            run = self.get(run_id)
            request = self._plan_request(run)
            approval = self._s.approvals.find_plan(run_id, request["args_hash"])
            if approval is None:
                approval = self._s.approvals.request(
                    kind="plan",
                    tool="mission_plan",
                    level=1,
                    agent_id="jarvis",
                    run_id=run_id,
                    project_id=run["project_id"],
                    reason="Revisa el plan antes de que el equipo empiece",
                    **request,
                )
            if approval["status"] == "pending":
                self._set(run_id, "awaiting_plan", "Esperando tu visto bueno al plan")
                self._leave(run_id)
                approval = await control.guard(self._s.approvals.wait(approval["id"]))
            if approval["status"] == "approved":
                return await control.checkpoint()
            if approval["status"] == "denied" and approval["note"].strip():
                await control.checkpoint()
                self._note(run_id, "decision", "El usuario pide cambios en el plan", {"feedback": approval["note"]}, "user")
                self._set(run_id, "planning")
                await self._plan(self.get(run_id), control, approval["note"])
                continue
            raise RunCancelled(
                {"denied": "No aprobaste el plan", "expired": "El plan caducó sin respuesta"}.get(approval["status"], "Cancelado por ti")
            )

    # ── Trabajo ──────────────────────────────────────────────────────
    async def _work(self, run_id: str, control: RunControl) -> Rows:
        """Ejecuta el grafo de tareas respetando dependencias. Devuelve las que no se completaron."""
        run = self.get(run_id)
        sources = SourceRegistry(run["options"].get("sources"))
        limit = max(1, int(run["options"]["max_parallel"]))
        running: dict[asyncio.Task[None], str] = {}
        stop: BaseException | None = None
        try:
            while True:
                tasks = {t["key"]: t for t in self.tasks(run_id)}
                if stop is None:
                    self._skip_orphans(run_id, tasks)
                    tasks = {t["key"]: t for t in self.tasks(run_id)}
                    ready = [
                        t
                        for t in tasks.values()
                        if t["status"] in ("pending", "auditing")
                        and t["key"] not in running.values()
                        and all(tasks[d]["status"] in ("completed", "skipped") for d in t["depends_on"])
                    ]
                    chosen = ready[: limit - len(running)]
                    for task in chosen:
                        job = asyncio.create_task(self._run_task(run, task, tasks, control, sources))
                        running[job] = task["key"]
                    if running and not chosen and not self._busy(run_id):
                        self._leave(run_id)
                if not running:
                    break
                done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for job in done:
                    running.pop(job)
                    if (error := job.exception()) and stop is None:
                        stop = error
                        control.pause()  # el resto se detiene en su próximo punto seguro
        finally:
            for job in running:
                job.cancel()
            if running:
                await asyncio.wait(running)
            self._db.update("runs", run_id, {"options": dumps({**self.get(run_id)["options"], "sources": sources.items})})
        if stop:
            raise stop
        return [t for t in self.tasks(run_id) if t["status"] != "completed"]

    def _skip_orphans(self, run_id: str, tasks: dict[str, dict[str, Any]]) -> None:
        """Lo que dependía de algo que falló no se intenta a ciegas."""
        changed = True
        while changed:
            changed = False
            for task in tasks.values():
                broken = [d for d in task["depends_on"] if tasks[d]["status"] in ("failed", "cancelled")]
                if task["status"] == "pending" and broken:
                    task["status"] = "failed"
                    self._task(task["id"], run_id, status="failed", error=f"Dependía de «{tasks[broken[0]]['title']}», que no se completó")
                    changed = True

    def _task(self, task_id: str, run_id: str, **changes: Any) -> None:
        self._db.update("run_tasks", task_id, changes)
        if "status" in changes:
            self._bus.emit("run.task", persist=False, run_id=run_id, data={"task_id": task_id, "status": changes["status"]})

    async def _run_task(
        self, run: dict[str, Any], task: dict[str, Any], tasks: dict[str, dict[str, Any]], control: RunControl, sources: SourceRegistry
    ) -> None:
        """Una tarea completa: ejecutar, comprobar, auditar y corregir hasta el máximo de intentos."""
        run_id, task_id = run["id"], task["id"]
        agent = self._s.agents.usable(task["agent_id"])
        tools = self._s.runner.offered(agent, exclude=frozenset({"mission_start"}))
        ctx = self._context(run, agent, tools, sources, task_id)
        ctx.on_wait = lambda active: self._on_wait(run_id, task_id, active)
        state = loads(self._db.value("SELECT state FROM run_tasks WHERE id = ?", (task_id,)))
        criteria = (run["plan"] or {}).get("success_criteria", [])
        inputs = self._inputs(task, tasks)
        done = {task["key"], *(i["key"] for i in inputs)}
        others = [t for t in tasks.values() if t["key"] not in done]
        brief = prompts.assignment(run["goal"], criteria, task, (task["seq"], len(tasks)), inputs, others, ctx.workspace.listing(40), tools)
        attempts, waits = task["attempts"], 0
        messages: list[Message] | None = None
        if state is None:
            messages = [Message("system", self._s.runner.system_prompt(agent, tools)), Message("user", brief)]
            self._s.runner.message(run_id, task_id, "jarvis", agent["id"], "assignment", brief)
        self._db.update("run_tasks", task_id, {"started_at": task["started_at"] or now_iso()})
        output, calls = task["output"], (state or {}).get("calls", [])
        skip_run = task["status"] == "auditing" and bool(output)
        maximum = max(1, int(run["options"]["max_attempts"]))

        while True:
            if not skip_run:
                if messages:  # intento nuevo o corrección; continuar tras una pausa no gasta intento
                    attempts += 1
                self._task(task_id, run_id, status="running", attempts=attempts, error=None)
                try:
                    result = await self._s.runner.run(
                        agent,
                        ctx,
                        control,
                        messages,
                        state=state,
                        save=lambda s: self._save_state(task_id, s),
                        settle=partial(self._unsaved, ctx.workspace, task, tools),
                    )
                    output, calls = result.text, result.calls
                    problem = NO_STEPS if result.forced else ""
                except (RunPaused, RunCancelled, BudgetExceeded):
                    raise
                except Unavailable as error:
                    # El modelo no responde: se espera un poco y, si sigue igual, la misión queda en pausa (no fallida).
                    if waits >= len(RETRY_WAITS) or error.code in ("model_missing", "external_disabled"):
                        raise
                    self._note(
                        run_id,
                        "error",
                        "El modelo no responde: se reintenta",
                        {"error": error.message, "wait_s": RETRY_WAITS[waits]},
                        agent["id"],
                        task_id,
                    )
                    await control.guard(asyncio.sleep(RETRY_WAITS[waits]))
                    waits, messages = waits + 1, None
                    state = loads(self._db.value("SELECT state FROM run_tasks WHERE id = ?", (task_id,)))
                    continue
                except JarvisError as error:
                    output, problem = "", error.message
                    self._note(run_id, "error", f"Falló el intento {attempts}", {"error": error.message}, agent["id"], task_id)
                self._s.runner.message(run_id, task_id, agent["id"], "auditor", "result", output or problem)
                self._task(task_id, run_id, status="auditing", output=output)
            else:
                problem = ""
            skip_run = False
            audit = await self._audit_task(run, task, output, calls, problem, control, ctx.unsourced())
            self._db.update("run_tasks", task_id, {"audit": dumps(audit)})
            if audit["approved"]:
                self._s.runner.message(run_id, task_id, "auditor", "jarvis", "approval", audit["summary"])
                self._task(task_id, run_id, status="completed", finished_at=now_iso())
                self._bus.emit(
                    "run.task_done",
                    f"{agent['name']} terminó: {task['title']}",
                    actor=agent["id"],
                    run_id=run_id,
                    project_id=run["project_id"],
                    category="agent",
                )
                return
            if attempts < maximum:
                order = audit["corrections"] or "; ".join(audit["issues"])
                self._s.runner.message(run_id, task_id, "auditor", agent["id"], "correction", order)
                state = loads(self._db.value("SELECT state FROM run_tasks WHERE id = ?", (task_id,)))
                messages = [
                    Message(
                        "user",
                        f"El auditor ha revisado tu trabajo y pide correcciones:\n{order}\n\n"
                        "Corrige lo necesario usando tus herramientas y entrega de nuevo el resultado completo.",
                    )
                ]
                continue
            if audit["usable"]:
                self._accept(run_id, task_id, audit)
                return
            outcome = await self._recover_task(run, task, audit, control)
            if outcome is None:
                return
            agent, instructions = outcome
            tools = self._s.runner.offered(agent, exclude=frozenset({"mission_start"}))
            ctx = self._context(run, agent, tools, sources, task_id)
            ctx.on_wait = lambda active: self._on_wait(run_id, task_id, active)
            task = {**task, "agent_id": agent["id"], "instructions": instructions}
            brief = prompts.assignment(
                run["goal"], criteria, task, (task["seq"], len(tasks)), inputs, others, ctx.workspace.listing(40), tools
            )
            messages, state, calls = [Message("system", self._s.runner.system_prompt(agent, tools)), Message("user", brief)], None, []
            attempts, maximum = 0, 1
            self._s.runner.message(run_id, task_id, "jarvis", agent["id"], "assignment", brief)

    def _accept(self, run_id: str, task_id: str, audit: dict[str, Any]) -> None:
        """Se da por bueno con lo que queda pendiente a la vista: lo leen quienes siguen y sale en la entrega."""
        self._s.runner.message(run_id, task_id, "auditor", "jarvis", "approval", f"Aceptado con reservas: {'; '.join(audit['issues'])}")
        self._task(task_id, run_id, status="completed", finished_at=now_iso())

    @staticmethod
    def _unsaved(workspace: Workspace, task: dict[str, Any], tools: Iterable[str], text: str) -> ToolCall | None:
        """El documento prometido que el agente ha escrito entero en su respuesta en lugar de en el archivo."""
        there = {f.name for f in workspace.files()}
        absent = [n for n in expected_files(task["deliverable"]) if Path(n).name not in there and writes(n, tools) == "document_create"]
        if len(absent) != 1 or not (found := as_document(text, absent[0])):
            return None
        title, markdown = found
        title = clip(title or task["title"], 160)
        return ToolCall("document_create", {"path": absent[0], "title": title, "markdown": f"# {title}\n\n{markdown}"})

    @staticmethod
    def _inputs(task: dict[str, Any], tasks: dict[str, dict[str, Any]]) -> Rows:
        """Lo que han hecho las tareas anteriores: primero de las que depende y después las que hicieron falta para esas."""
        found: dict[str, dict[str, Any]] = {}
        queue = list(task["depends_on"])
        while queue:
            key = queue.pop(0)
            if key not in found:
                found[key] = tasks[key]
                queue += tasks[key]["depends_on"]
        return list(found.values())

    def _on_wait(self, run_id: str, task_id: str, active: bool) -> None:
        self._waiting[run_id] = max(0, self._waiting.get(run_id, 0) + (1 if active else -1))
        self._task(task_id, run_id, status="waiting_approval" if active else "running")
        waiting = self._waiting[run_id] > 0
        if waiting and not self._busy(run_id):
            self._leave(run_id)
        self._set(run_id, "waiting_approval" if waiting else "running", "Necesita tu autorización" if waiting else "")

    # ── Calidad ──────────────────────────────────────────────────────
    async def _pages_work(self, workspace: Workspace, artifacts: Rows) -> Rows:
        """Las páginas entregadas tienen que poder arrancar, digan lo que digan las pruebas de Python."""
        checks, produced = [], {Path(a["path"]).name for a in artifacts}
        for path in [f for f in workspace.files() if f.name in produced][:20]:
            error = await broken(self._s.sandbox, workspace.root, path)
            if error:
                checks.append({"name": f"El JavaScript de {path.name} no se puede leer", "ok": False, "detail": error, "sure": True})
        return checks

    async def _audit_task(
        self, run: dict[str, Any], task: dict[str, Any], output: str, calls: Rows, problem: str, control: RunControl, bare: bool
    ) -> dict[str, Any]:
        """Primero los hechos (¿existe?, ¿es válido?, ¿pasan las pruebas?) y solo después la opinión del auditor."""
        workspace = self._workspace(run)
        artifacts = [a for a in self._s.artifacts.list(run_id=run["id"]) if a["task_id"] == task["id"]]
        checks = verify(workspace.root, workspace.files(), task["deliverable"], output, artifacts, calls)
        checks += await self._pages_work(workspace, artifacts)
        tools = self._s.runner.offered(self._s.agents.usable(task["agent_id"]))
        programs = [Path(a["path"]).name for a in artifacts if a["path"].endswith((".py", ".js", ".mjs"))]
        if programs and RUNNERS & set(tools) and not any(c["tool"] in RUNNERS for c in calls):
            told = f"nadie ha ejecutado {' ni '.join(programs[:4])}: pruébalo y corrige lo que falle"
            checks.append({"name": "El programa se ha probado", "ok": False, "detail": told, "sure": False})
        if problem:
            checks.append({"name": "Terminó el trabajo", "ok": False, "detail": problem, "sure": True})
        failed = [c for c in checks if not c["ok"]]
        absent = [name for name in expected_files(task["deliverable"]) if any(c["name"] == f"Existe {name}" for c in failed)]
        audit = Audit(
            approved=not failed,
            issues=[
                f"Falta {c['name'].removeprefix('Existe ')}: no se ha creado"
                if c["name"].removeprefix("Existe ") in absent
                else f"{c['name']}: {c['detail'] or 'no se cumple'}"
                for c in failed
            ],
            corrections="; ".join(
                [
                    f"No has creado {name}. Créalo ahora{f' con {tool}' if (tool := writes(name, tools)) else ''} y pon dentro el contenido completo"
                    for name in absent
                ]
                + [
                    "Te quedaste sin pasos: acaba lo que falta, empezando por lo más importante"
                    if c["detail"] == NO_STEPS
                    else f"Resuelve esto: {c['name']} ({c['detail']})"
                    for c in failed
                    if c["name"].removeprefix("Existe ") not in absent
                ]
            ),
        )
        reviewed = False
        if run["options"]["audit"] and output and not absent:  # sin el archivo prometido no hay nada sobre lo que opinar
            shown = artifacts[:5]
            files = "\n\n".join(self._excerpt(workspace, a, 24_000 // len(shown)) for a in shown)
            messages = [
                Message("system", prompts.AUDITOR),
                Message(
                    "user",
                    f"ENCARGO\n{task['title']}\n{clip(task['instructions'], 2500)}\n\nRESULTADO ESPERADO\n{task['deliverable']}\n\n"
                    f"COMPROBACIONES AUTOMÁTICAS\n{prompts.evidence(checks)}\n{prompts.BARE if bare else ''}{prompts.OFFLINE if programs else ''}\n"
                    f"HERRAMIENTAS USADAS (cómo ha quedado cada cosa)\n{prompts.log(calls)}"
                    f"\n\nRESPUESTA DE {task['agent_id'].upper()}\n{prompts.excerpt(output, 6000)}"
                    + (f"\n\nARCHIVOS ENTREGADOS\n{files}" if files else ""),
                ),
            ]
            try:
                opinion = await control.guard(
                    self._s.models.structured("auditor", messages, Audit, run_id=run["id"], on_completion=control.charge)
                )
                reviewed = True
                if programs:
                    opinion = attainable(opinion, run["goal"], code_of(workspace.files()))
                audit = Audit(
                    points=opinion.points,
                    approved=opinion.approved and not failed,
                    issues=[*audit.issues, *opinion.issues],
                    corrections="; ".join(filter(None, [audit.corrections, opinion.corrections])),
                )
            except (RunPaused, RunCancelled, Unavailable):
                raise
            except JarvisError as error:
                self._note(run["id"], "error", "El auditor no pudo opinar", {"error": error.message}, "auditor", task["id"])
        met = [*(c["ok"] for c in checks), *(p.met for p in audit.points)]
        summary = ("Aprobado" if audit.approved else "Necesita correcciones") + (f" ({sum(met)} de {len(met)} puntos)" if met else "")
        self._note(
            run["id"],
            "audit",
            f"{summary}: {task['title']}",
            {
                "approved": audit.approved,
                "points": [p.model_dump() for p in audit.points],
                "issues": audit.issues,
                "corrections": audit.corrections,
                "checks": checks,
                "reviewed_by_model": reviewed,
            },
            "auditor",
            task["id"],
        )
        return {
            **audit.model_dump(),
            "checks": checks,
            "summary": summary,
            "reviewed": reviewed,
            "usable": bool(output) and not any(c["sure"] for c in failed),  # solo quedan reparos de opinión
            # Lo prometido está, aunque tenga fallos.
            "delivered": bool(output) and not absent and not problem and all(c["name"] != ANSWER for c in failed),
        }

    @staticmethod
    def _excerpt(workspace: Workspace, artifact: dict[str, Any], limit: int) -> str:
        path = next((f for f in workspace.files() if f.name == Path(artifact["path"]).name), None)
        if path is None or artifact["kind"] in ("gráfico", "archivo") or path.suffix in (".docx", ".xlsx", ".pdf", ".db", ".sqlite"):
            return f"[{artifact['title']}: {artifact['kind']}, {artifact['size']} bytes]"
        return f"[{workspace.display(path)}]\n{prompts.excerpt(path.read_text(encoding='utf-8', errors='replace'), limit)}"

    async def _recover_task(
        self, run: dict[str, Any], task: dict[str, Any], audit: dict[str, Any], control: RunControl
    ) -> tuple[dict[str, Any], str] | None:
        """El coordinador decide una única vez cómo salvar una tarea atascada."""
        run_id, issues = run["id"], "; ".join(audit["issues"]) or "No cumple lo pedido"
        used = set(self.get(run_id)["options"].get("recovered", []))
        files = expected_files(task["deliverable"])
        everyone = self._s.agents.workers()
        agents = [a for a in everyone if all(writes(name, self._s.runner.offered(a)) for name in files)] or everyone
        decision = Recovery(action="abort", reason="Ya se intentó recuperar una vez")
        if task["key"] not in used:
            self._db.update("runs", run_id, {"options": dumps({**self.get(run_id)["options"], "recovered": [*used, task["key"]]})})
            try:
                decision = await control.guard(
                    self._s.models.structured(
                        "planner",
                        [
                            Message("system", prompts.RECOVERY.format(agents="; ".join(f"{a['id']} ({a['role']})" for a in agents))),
                            Message(
                                "user",
                                f"OBJETIVO\n{run['goal']}\n\nTAREA ATASCADA ({task['agent_id']})\n{task['title']}: {task['instructions']}\n\n"
                                f"PROBLEMAS\n{issues}\n\nÚLTIMO RESULTADO\n{clip(audit.get('output') or task['output'], 1500)}",
                            ),
                        ],
                        recovery_shape(a["id"] for a in agents),
                        run_id=run_id,
                        on_completion=control.charge,
                    )
                )
            except (RunPaused, RunCancelled, Unavailable):
                raise
            except JarvisError as error:
                decision = Recovery(action="abort", reason=f"No se pudo decidir cómo seguir: {error.message}")
        valid = {a["id"]: a for a in agents}
        named = [a for a in valid if a != task["agent_id"] and re.search(rf"\b{a}\b", f"{decision.reason} {decision.instructions}")]
        chosen = (decision.agent or next(iter(named), "")) if decision.action == "reassign" else ""  # a veces solo lo nombra en el motivo
        agent = valid.get(chosen or task["agent_id"])
        again = decision.action in ("retry", "reassign") and agent is not None
        self._note(
            run_id,
            "decision",
            "Se acepta con sus fallos a la vista"
            if audit["delivered"] and not again
            else {
                "retry": "Se reintenta con otro encargo",
                "reassign": "Se cambia de agente",
                "skip": "Se continúa sin esta tarea",
                "abort": "La tarea no se puede completar",
            }[decision.action],
            {"task": task["title"], "reason": decision.reason, "agent": chosen},
            task_id=task["id"],
        )
        if again and agent:
            instructions = decision.instructions if len(decision.instructions) >= 15 else task["instructions"]
            self._db.update("run_tasks", task["id"], {"agent_id": agent["id"], "instructions": instructions, "state": "null"})
            return agent, instructions
        if audit["delivered"]:  # lo que hay vale más que nada: se entrega con sus fallos a la vista
            self._accept(run_id, task["id"], audit)
        elif decision.action == "skip":
            self._task(task["id"], run_id, status="skipped", error=f"{issues}. {decision.reason}", finished_at=now_iso())
        else:
            self._task(task["id"], run_id, status="failed", error=f"{issues}. {decision.reason}", finished_at=now_iso())
            self._bus.emit(
                "run.task_failed",
                f"No se completó: {task['title']}",
                level="error",
                run_id=run_id,
                project_id=run["project_id"],
                category="agent",
                data={"issues": audit["issues"]},
            )
        return None

    # ── Entrega ──────────────────────────────────────────────────────
    async def _conclude(self, run_id: str, control: RunControl, pending: Rows) -> None:
        run, tasks = self.get(run_id), self.tasks(run_id)
        done = [t for t in tasks if t["status"] == "completed"]
        if not done:
            raise JarvisError("Ninguna tarea se pudo completar: " + "; ".join(f"{t['title']}: {t['error']}" for t in pending)[:900])
        reservations = [f"{t['title']}: {t['error'] or 'no se completó'}" for t in pending]
        reservations += [
            f"{t['title']}: {issue}" for t in done if t["audit"] and not t["audit"]["approved"] for issue in t["audit"]["issues"]
        ]
        reservations += [f"Pediste {name} y no se ha creado" for name in self._wanted(run)]
        if len(tasks) == 1:
            text = tasks[0]["output"]
            shown = ("points", "checks", "approved", "issues", "corrections")
            audit = {k: tasks[0]["audit"].get(k, []) for k in shown} if tasks[0]["audit"] else None
        else:
            text, audit = await self._synthesize(run, tasks, reservations, control)
        if reservations and audit:
            audit = {**audit, "approved": False, "issues": list(dict.fromkeys([*audit["issues"], *reservations]))}
        text = SourceRegistry(run["options"].get("sources")).clean(text)
        if missing := self._missing(run, pending):
            text += "\n\n---\n\n**Sin hacer:**\n" + "\n".join(f"- {line}" for line in missing)
        if faults := self._faults(done):
            text += "\n\n---\n\n**Entregado con fallos:**\n" + "\n".join(f"- {line}" for line in faults)
        if self._bare(run, done):
            web = self._s.settings.integrations.web
            text += f"\n\n---\n\n{NO_SOURCES} " + (
                "La investigación es conocimiento general del modelo, sin verificar."
                if web
                else "Internet está apagado y no se ha usado ningún documento tuyo, así que la investigación es conocimiento general del modelo, "
                "sin verificar. Para tenerla con fuentes, añade documentos en Knowledge o activa internet en Settings → Integraciones."
            )
        self._deliver(run, text, audit, failed=any(t["status"] == "failed" for t in tasks))

    def _missing(self, run: dict[str, Any], pending: Rows) -> Strings:
        """Lo que no se ha hecho lo dice el programa: un modelo pequeño puede presentarlo como terminado."""
        there = {f.name for f in self._workspace(run).files()}
        lines = []
        for task in pending:
            absent = [name for name in expected_files(task["deliverable"]) if Path(name).name not in there]
            lines.append(f"{task['title']}." + (f" No se ha creado {' ni '.join(absent)}." if absent else ""))
        told = " ".join(lines)
        return lines + [f"No se ha creado {name}, que habías pedido." for name in self._wanted(run) if name not in told]

    @staticmethod
    def _faults(tasks: Rows) -> Strings:
        """Lo que se ha entregado sin pasar una comprobación, dicho por el programa y no por el modelo."""
        return [
            f"{task['title']}. {check['detail'] if check['name'] == TESTS else f'{check["name"]}: {check["detail"]}'}"
            for task in tasks
            for check in (task["audit"] or {}).get("checks", [])
            if not check["ok"] and check.get("sure")
        ]

    def _bare(self, run: dict[str, Any], tasks: Rows) -> bool:
        """Se investigó y nadie consultó nada. El usuario tiene que saberlo, lo cuente o no el modelo."""
        sources = SourceRegistry(run["options"].get("sources"))
        return any(unsourced(self._s, t["agent_id"], run["id"], sources, t["id"]) for t in tasks)

    async def _synthesize(
        self, run: dict[str, Any], tasks: Rows, reservations: Strings, control: RunControl
    ) -> tuple[str, dict[str, Any] | None]:
        criteria = (run["plan"] or {}).get("success_criteria", [])
        share = max(1200, 14_000 // len(tasks))
        results = "\n\n".join(
            f"## {t['title']} ({t['agent_id']}, {'completada' if t['status'] == 'completed' else 'NO completada'})\n"
            f"{clip(t['output'] or t['error'] or '', share)}"
            for t in tasks
        )
        files = ", ".join(a["path"].split("/", 2)[-1] for a in self._s.artifacts.list(run_id=run["id"]))
        request = (
            f"{prompts.objective(run['goal'], criteria)}\n\nRESULTADOS DEL EQUIPO\n{results}\n\nARCHIVOS CREADOS\n{files or 'Ninguno'}"
            + (f"\n\nRESERVAS CONOCIDAS\n{'; '.join(reservations)}" if reservations else "")
            + (f"\n\nFUENTES\n{prompts.BARE}" if self._bare(run, tasks) else "")
            + ("\n\nCITAS\nConserva los números entre corchetes que lleva cada dato, como [1]." if run["options"].get("sources") else "")
        )
        messages = [Message("system", prompts.SYNTHESIS), Message("user", request)]
        override = self._s.runner.profile_of(self._s.agents.get("jarvis"))
        text, audit = "", None
        for round_number in range(2):
            await control.checkpoint()
            completion = await control.guard(self._s.models.chat("agent:jarvis", messages, run_id=run["id"], override=override))
            control.charge(completion)
            text = without_name(completion.content.strip()) or text
            if not run["options"]["audit"]:
                break
            try:
                opinion = await control.guard(
                    self._s.models.structured(
                        "auditor",
                        [
                            Message(
                                "system",
                                prompts.AUDITOR + prompts.FINAL_AUDIT,
                            ),
                            Message("user", f"{request}\n\nRESPUESTA FINAL PARA EL USUARIO\n{prompts.excerpt(text, 7000)}"),
                        ],
                        Audit,
                        run_id=run["id"],
                        on_completion=control.charge,
                    )
                )
            except (RunPaused, RunCancelled, Unavailable):
                raise
            except JarvisError as error:
                self._note(run["id"], "error", "La auditoría final no se pudo hacer", {"error": error.message}, "auditor")
                break
            audit = opinion.model_dump()
            self._note(
                run["id"],
                "audit",
                f"Auditoría final: {'aprobada' if opinion.approved else 'con reparos'}",
                audit,
                "auditor",
            )
            self._s.runner.message(
                run["id"],
                None,
                "auditor",
                "jarvis",
                "approval" if opinion.approved else "correction",
                "Resultado final aprobado" if opinion.approved else (opinion.corrections or "; ".join(opinion.issues)),
            )
            if opinion.approved or round_number:
                break
            messages += [
                Message("assistant", text),
                Message(
                    "user",
                    f"El auditor pide corregir esto en tu respuesta antes de entregarla:\n{opinion.corrections or '; '.join(opinion.issues)}\n\n"
                    "Escríbela de nuevo completa. Solo puedes cambiar este texto: los archivos y el trabajo del equipo están cerrados. "
                    "No digas que has corregido, añadido o creado nada: lo que no esté hecho, cuéntalo como pendiente.",
                ),
            ]
        return text, audit

    def _deliver(self, run: dict[str, Any], text: str, audit: dict[str, Any] | None, *, failed: bool) -> None:
        run_id = run["id"]
        clean = not failed and (audit is None or audit["approved"])
        reason = "" if clean else "Terminada con partes sin completar" if failed else "Terminada con reservas del auditor"
        self._s.runner.message(run_id, None, "jarvis", "user", "report", text)
        self._close(run_id, "failed" if failed else "completed", reason=reason, result=text, audit=audit)

    def _close(self, run_id: str, status: str, *, reason: str = "", result: str | None = None, audit: dict[str, Any] | None = None) -> None:
        """Punto final único: estado, avisos, tarea vinculada, conversación y memoria."""
        run = self.get(run_id)
        self._s.approvals.cancel_for(run_id=run_id)
        self._db.execute(
            "UPDATE run_tasks SET status = 'cancelled' WHERE run_id = ? AND status IN ('pending','running','waiting_approval','auditing')",
            (run_id,),
        )
        changes: dict[str, Any] = {"finished_at": now_iso(), "error": reason if status == "failed" else None}
        if result is not None:
            changes["result"] = result
        if audit is not None:
            changes["audit"] = dumps(audit)
        self._set(run_id, status, reason, **changes)
        run = self.get(run_id)
        name, link = _text(run), f"/activity/{run_id}"
        kind = "Misión" if run["kind"] == "mission" else "Encargo"
        words = {
            "completed": f"{kind} completad{'a' if kind == 'Misión' else 'o'}",
            "failed": f"{kind}: no se pudo completar",
            "cancelled": f"{kind} cancelad{'a' if kind == 'Misión' else 'o'}",
        }
        self._bus.emit(
            f"run.{status}",
            f"{words[status]}: {name}" + (f". {reason}" if reason else ""),
            run_id=run_id,
            project_id=run["project_id"],
            level={"completed": "info", "failed": "error", "cancelled": "warning"}[status],
            actor=run["agent_id"],
            data={
                "run": {
                    "id": run_id,
                    "title": name,
                    "kind": run["kind"],
                    "agent_id": run["agent_id"],
                    "project_id": run["project_id"],
                    "status": status,
                    "result": one_line(plain(run["result"] or ""), 400),
                }
            },
        )
        if status != "cancelled" and not run["automation_run_id"]:
            self._s.notifier.send(
                f"{words[status]}",
                f"{name}. {reason}".strip(". "),
                link=link,
                level="error" if status == "failed" else "warning" if reason else "success",
            )
        if run["project_task_id"] and status == "completed":
            self._s.projects.update_task(
                run["project_task_id"],
                {"result": clip(run["result"], 20_000), "status": "review" if reason else "done"},
                actor=run["agent_id"],
            )
            self._db.update("tasks", run["project_task_id"], {"last_run_id": run_id})
        if run["conversation_id"] and status != "cancelled":
            self._s.chat.announce(run)
        if status == "completed" and run["kind"] == "mission":
            self._s.spawn(self._remember(run))

    async def _remember(self, run: dict[str, Any]) -> None:
        try:
            await self._s.memory.record_episode(
                f"Misión completada: {one_line(run['goal'], 220)}. Resultado: {one_line(plain(run['result'] or ''), 240)}",
                source_type="run",
                source_id=run["id"],
                project_id=run["project_id"],
            )
        except JarvisError as error:
            log.info("No se guardó el episodio: %s", error.message)
