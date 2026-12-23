"""Gestión de proyectos: tareas, dependencias, fechas, salud e informes."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.config import Config
from ..core.db import Database, Row
from ..core.errors import Conflict, Invalid, NotFound
from ..core.events import EventBus
from ..core.util import amount, dumps, human_date, loads, local_now, new_id, now_iso, slugify, today
from ..llm.base import Message
from ..llm.gateway import INTERACTIVE, ModelGateway
from .schedule import plan as schedule_plan
from .schedule import topological

ProjectStatus = Literal["planning", "active", "paused", "completed", "archived"]
TaskStatus = Literal["backlog", "todo", "in_progress", "review", "blocked", "done", "cancelled"]
Priority = Literal["low", "medium", "high", "critical"]

CLOSED = ("done", "cancelled")
PROJECT_NAMES = {"planning": "en preparación", "active": "activo", "paused": "en pausa", "completed": "terminado", "archived": "archivado"}
STATUS_NAMES = {
    "backlog": "Ideas",
    "todo": "Por hacer",
    "in_progress": "En curso",
    "review": "En revisión",
    "blocked": "Bloqueada",
    "done": "Hecha",
    "cancelled": "Cancelada",
}
PRIORITY_NAMES = {"low": "baja", "medium": "media", "high": "alta", "critical": "crítica"}


Rows = list[dict[str, Any]]
Strings = list[str]


def _date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        raise ValueError("Usa el formato AAAA-MM-DD") from None


# Cómo se llama cada parte de un proyecto al contarte qué ha cambiado.
PARTS = {
    "name": "el nombre",
    "description": "la descripción",
    "objectives": "los objetivos",
    "status": "el estado",
    "priority": "la prioridad",
    "start_date": "la fecha de inicio",
    "due_date": "la fecha de fin",
    "agents": "el equipo",
    "documentation": "la documentación",
    "results": "los resultados",
}


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=4000)
    objectives: list[str] = Field(default_factory=list, max_length=20)
    status: ProjectStatus = "active"
    priority: Priority = "medium"
    start_date: str | None = None
    due_date: str | None = None
    agents: list[str] = Field(default_factory=list)
    documentation: str = Field("", max_length=100_000)
    results: str = Field("", max_length=100_000)

    _dates = field_validator("start_date", "due_date")(_date)

    @model_validator(mode="after")
    def _order(self) -> ProjectIn:
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValueError("La fecha de fin es anterior a la de inicio")
        return self


class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=8000)
    status: TaskStatus = "todo"
    priority: Priority = "medium"
    parent_id: str | None = None
    agent_id: str | None = None
    start_date: str | None = None
    due_date: str | None = None
    estimate_hours: float | None = Field(None, gt=0, le=2000)
    depends_on: list[str] = Field(default_factory=list)
    result: str = Field("", max_length=100_000)

    _dates = field_validator("start_date", "due_date")(_date)


class PlannedTask(BaseModel):
    title: str = Field(description="Acción concreta que empieza por un verbo", min_length=3, max_length=160)
    description: str = Field(description="Qué hay que hacer y cómo se sabe que está terminado", max_length=1200)
    agent: str = Field("", description="Agente más adecuado, o vacío si debe hacerla la persona")
    priority: Priority = "medium"
    estimate_hours: float = Field(description="Horas de trabajo estimadas", gt=0, le=400)
    depends_on: list[int] = Field(default_factory=list, description="Números de tareas anteriores imprescindibles")
    subtasks: list[str] = Field(default_factory=list, max_length=8)


class ProjectPlan(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(max_length=1500)
    objectives: list[str] = Field(min_length=1, max_length=6)
    tasks: list[PlannedTask] = Field(min_length=2, max_length=14)

    @model_validator(mode="after")
    def _acyclic(self) -> ProjectPlan:
        for number, task in enumerate(self.tasks, 1):
            wrong = [d for d in task.depends_on if not 1 <= d < number]
            if wrong:
                raise ValueError(f"La tarea {number} solo puede depender de tareas anteriores (1 a {number - 1}), no de {wrong}")
        return self


PLAN_PROMPT = """Eres el estratega de JARVIS. Conviertes una idea en un proyecto ejecutable.
Hoy es {today}. Agentes disponibles: {agents}.

Reglas:
- Entre 4 y 10 tareas concretas y verificables, en orden lógico.
- «depends_on» solo contiene números de tareas anteriores que sean imprescindibles. Lo que pueda hacerse en paralelo no lleva dependencia.
- Estimaciones realistas en horas. Asigna agente solo si la tarea puede hacerla un agente en el ordenador.
- Nada de relleno: cada tarea debe acercar al objetivo.
- Escribe en español."""


class ProjectService:
    def __init__(self, config: Config, db: Database, bus: EventBus, models: ModelGateway):
        self._config = config
        self._db = db
        self._bus = bus
        self._models = models

    # ── Proyectos ────────────────────────────────────────────────────
    def workspace(self, project_id: str) -> Path:
        return self._config.workspaces_dir / "proyectos" / self.get(project_id)["slug"]

    def _present(self, row: Row) -> dict[str, Any]:
        return {**row, "objectives": loads(row["objectives"], []), "agents": loads(row["agents"], [])}

    def get(self, project_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not row:
            raise NotFound("Ese proyecto no existe")
        return self._present(row)

    def find(self, reference: str) -> dict[str, Any]:
        """Por identificador o nombre aproximado."""
        row = self._db.one("SELECT * FROM projects WHERE id = ? OR lower(name) = lower(?)", (reference, reference)) or self._db.one(
            "SELECT * FROM projects WHERE status <> 'archived' AND instr(lower(name), lower(?)) > 0 ORDER BY updated_at DESC", (reference,)
        )
        if not row:
            names = ", ".join(r["name"] for r in self._db.all("SELECT name FROM projects WHERE status <> 'archived' LIMIT 20"))
            raise NotFound(f"No hay ningún proyecto «{reference}». Existentes: {names or 'ninguno'}")
        return self._present(row)

    def list(self, include_archived: bool = False) -> Rows:
        rows = self._db.all(
            f"SELECT * FROM projects {'' if include_archived else 'WHERE status <> ' + chr(39) + 'archived' + chr(39)} "
            "ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'planning' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END, updated_at DESC"
        )
        return [{**self._present(row), "summary": self.summary(row["id"])} for row in rows]

    def create(self, data: ProjectIn, actor: str = "user") -> dict[str, Any]:
        base = slugify(data.name, "proyecto", 48)
        slug, n = base, 2
        while self._db.one("SELECT 1 AS yes FROM projects WHERE slug = ?", (slug,)):
            slug, n = f"{base}-{n}", n + 1
        now = now_iso()
        project_id = new_id("prj")
        self._db.insert(
            "projects",
            {
                **data.model_dump(),
                "id": project_id,
                "slug": slug,
                "objectives": dumps(data.objectives),
                "agents": dumps(data.agents),
                "created_at": now,
                "updated_at": now,
                "completed_at": now if data.status == "completed" else None,
            },
        )
        self.workspace(project_id).mkdir(parents=True, exist_ok=True)
        self._bus.emit(
            "project.created",
            f"Proyecto creado: {data.name}",
            actor=actor,
            project_id=project_id,
            data={"project": {"id": project_id, "name": data.name}},
        )
        return self.get(project_id)

    def update(self, project_id: str, changes: dict[str, Any], actor: str = "user") -> dict[str, Any]:
        current = self.get(project_id)
        fields = ProjectIn.model_fields
        data = ProjectIn.model_validate({**{k: current[k] for k in fields}, **changes})
        row = {**data.model_dump(), "objectives": dumps(data.objectives), "agents": dumps(data.agents), "updated_at": now_iso()}
        finished = data.status == "completed" and current["status"] != "completed"
        if finished:
            row["completed_at"] = now_iso()
        elif data.status != "completed":
            row["completed_at"] = None
        self._db.update("projects", project_id, row)
        changed = sorted(k for k in changes if current.get(k) != getattr(data, k, None))
        if finished:
            self._bus.emit(
                "project.completed",
                f"Proyecto completado: {data.name}",
                actor=actor,
                project_id=project_id,
                data={"project": {"id": project_id, "name": data.name}},
            )
        elif changed:
            self._bus.emit(
                "project.updated",
                f"Proyecto «{data.name}»: cambios en {', '.join(PARTS[k] for k in changed)}",
                actor=actor,
                project_id=project_id,
                data={"changed": changed},
            )
        return self.get(project_id)

    def delete(self, project_id: str, actor: str = "user") -> None:
        """Borra el proyecto de JARVIS. Sus archivos se conservan en el disco."""
        project = self.get(project_id)
        active = self._db.value(
            "SELECT COUNT(*) FROM runs WHERE project_id = ? AND status IN ('running','planning','waiting_approval')", (project_id,)
        )
        if active:
            raise Conflict("Hay una misión en marcha en este proyecto: cancélala antes de borrarlo")
        self._db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self._bus.emit(
            "project.deleted", f"Proyecto eliminado: {project['name']} (sus archivos siguen en el disco)", actor=actor, level="warning"
        )

    # ── Tareas ───────────────────────────────────────────────────────
    def task(self, task_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            raise NotFound("Esa tarea no existe")
        return self._with_links([row])[0]

    def _with_links(self, rows: Rows) -> Rows:
        if not rows:
            return []
        ids = dumps([r["id"] for r in rows])
        depends: dict[str, Strings] = {}
        waiting: dict[str, Strings] = {}
        for link in self._db.all(
            "SELECT l.task_id, l.depends_on, t.status, t.title FROM task_dependencies l JOIN tasks t ON t.id = l.depends_on "
            "WHERE l.task_id IN (SELECT value FROM json_each(?))",
            (ids,),
        ):
            depends.setdefault(link["task_id"], []).append(link["depends_on"])
            if link["status"] not in CLOSED:
                waiting.setdefault(link["task_id"], []).append(link["title"])
        now = today()
        return [
            {
                **row,
                "depends_on": depends.get(row["id"], []),
                "waiting_for": waiting.get(row["id"], []),
                "overdue": bool(row["due_date"] and row["due_date"] < now and row["status"] not in CLOSED),
            }
            for row in rows
        ]

    def tasks(
        self,
        project_id: str | None = None,
        *,
        status: str | None = None,
        agent_id: str | None = None,
        open_only: bool = False,
        limit: int = 500,
    ) -> Rows:
        clauses, params = ["1 = 1"], []
        for column, value in (("t.project_id", project_id), ("t.status", status), ("t.agent_id", agent_id)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        if open_only:
            clauses.append("t.status NOT IN ('done', 'cancelled')")
        if not project_id:
            clauses.append("p.status IN ('active', 'planning')")
        rows = self._db.all(
            f"SELECT t.*, p.name AS project_name FROM tasks t JOIN projects p ON p.id = t.project_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY t.position, t.created_at LIMIT ?",
            (*params, limit),
        )
        return self._with_links(rows)

    def create_task(self, project_id: str, data: TaskIn, actor: str = "user") -> dict[str, Any]:
        self.get(project_id)
        self._check_links(project_id, None, data.parent_id, data.depends_on)
        task_id, now = new_id("tsk"), now_iso()
        position = (self._db.value("SELECT MAX(position) FROM tasks WHERE project_id = ?", (project_id,)) or 0) + 1024
        values = data.model_dump(exclude={"depends_on"})
        with self._db.tx():
            self._db.insert(
                "tasks",
                {
                    **values,
                    "id": task_id,
                    "project_id": project_id,
                    "position": position,
                    "created_at": now,
                    "updated_at": now,
                    "completed_at": now if data.status == "done" else None,
                },
            )
            for parent in dict.fromkeys(data.depends_on):
                self._db.insert("task_dependencies", {"task_id": task_id, "depends_on": parent})
            self._db.update("projects", project_id, {"updated_at": now})
        self._bus.emit("task.created", f"Tarea creada: {data.title}", actor=actor, project_id=project_id, data={"task_id": task_id})
        return self.task(task_id)

    def _check_links(self, project_id: str, task_id: str | None, parent_id: str | None, depends_on: Strings) -> None:
        rows = self._db.all("SELECT id, parent_id FROM tasks WHERE project_id = ?", (project_id,))
        parents = {r["id"]: r["parent_id"] for r in rows}
        missing = [t for t in (*([parent_id] if parent_id else []), *depends_on) if t not in parents]
        if missing:
            raise Invalid("Las dependencias y la tarea superior deben ser del mismo proyecto")
        cursor = parent_id
        while cursor:
            if cursor == task_id:
                raise Invalid("Una tarea no puede ser subtarea de sí misma")
            cursor = parents.get(cursor)
        links: dict[str, Strings] = {}
        for link in self._db.all(
            "SELECT l.* FROM task_dependencies l JOIN tasks t ON t.id = l.task_id WHERE t.project_id = ?", (project_id,)
        ):
            links.setdefault(link["task_id"], []).append(link["depends_on"])
        links[task_id or "nueva"] = depends_on
        try:
            topological([*parents, "nueva"], links)
        except ValueError:
            raise Invalid("Esa dependencia crearía un ciclo: dos tareas se esperarían mutuamente") from None

    def update_task(self, task_id: str, changes: dict[str, Any], actor: str = "user") -> dict[str, Any]:
        current = self.task(task_id)
        position = changes.pop("position", None)
        data = TaskIn.model_validate({**{k: current[k] for k in TaskIn.model_fields}, **changes})
        if "depends_on" in changes or "parent_id" in changes:
            self._check_links(current["project_id"], task_id, data.parent_id, data.depends_on)
        now = now_iso()
        row = {**data.model_dump(exclude={"depends_on"}), "updated_at": now}
        finished = data.status == "done" and current["status"] != "done"
        if finished:
            row["completed_at"] = now
        elif data.status != "done":
            row["completed_at"] = None
        if position is not None:
            row["position"] = float(position)
        with self._db.tx():
            self._db.update("tasks", task_id, row)
            if "depends_on" in changes:
                self._db.execute("DELETE FROM task_dependencies WHERE task_id = ?", (task_id,))
                for parent in dict.fromkeys(data.depends_on):
                    self._db.insert("task_dependencies", {"task_id": task_id, "depends_on": parent})
            self._db.update("projects", current["project_id"], {"updated_at": now})
        task = self.task(task_id)
        brief = {"task": {k: task[k] for k in ("id", "title", "status", "project_id", "agent_id", "due_date")}}
        if finished:
            self._bus.emit("task.completed", f"Tarea terminada: {data.title}", actor=actor, project_id=current["project_id"], data=brief)
        elif data.status != current["status"]:
            self._bus.emit(
                "task.moved",
                f"{data.title}: {STATUS_NAMES[current['status']]} → {STATUS_NAMES[data.status]}",
                actor=actor,
                project_id=current["project_id"],
                data=brief,
            )
        else:
            self._bus.emit(
                "task.updated",
                f"Tarea modificada: {data.title}",
                actor=actor,
                project_id=current["project_id"],
                data=brief,
                persist=bool(set(changes)),
            )
        if data.status in CLOSED and current["status"] not in CLOSED:
            self._announce_unblocked(self._waiting_on([task_id]), actor)
        return task

    def _waiting_on(self, task_ids: Strings) -> Strings:
        """Las tareas que no pueden empezar hasta que terminen estas."""
        rows = self._db.all(
            "SELECT DISTINCT task_id FROM task_dependencies WHERE depends_on IN (SELECT value FROM json_each(?))", (dumps(task_ids),)
        )
        return [r["task_id"] for r in rows if r["task_id"] not in task_ids]

    def _announce_unblocked(self, task_ids: Strings, actor: str) -> None:
        for task in map(self.task, task_ids):
            if not task["waiting_for"] and task["status"] not in CLOSED:
                if task["status"] == "blocked":
                    self._db.update("tasks", task["id"], {"status": "todo", "updated_at": now_iso()})
                self._bus.emit(
                    "task.unblocked",
                    f"Ya se puede empezar: {task['title']}",
                    actor=actor,
                    project_id=task["project_id"],
                    data={"task": {"id": task["id"], "title": task["title"], "project_id": task["project_id"]}},
                )

    def delete_task(self, task_id: str, actor: str = "user") -> None:
        task = self.task(task_id)
        gone = self._db.all(
            "WITH RECURSIVE branch(id) AS (SELECT ? UNION SELECT t.id FROM tasks t JOIN branch b ON t.parent_id = b.id) "
            "SELECT t.id, t.status FROM tasks t JOIN branch USING (id)",
            (task_id,),
        )
        ids = {r["id"] for r in gone}
        freed = [t for t in self._waiting_on([r["id"] for r in gone if r["status"] not in CLOSED]) if t not in ids]
        self._db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._bus.emit("task.deleted", f"Tarea eliminada: {task['title']}", actor=actor, project_id=task["project_id"])
        self._announce_unblocked(freed, actor)

    # ── Seguimiento ──────────────────────────────────────────────────
    def summary(self, project_id: str) -> dict[str, Any]:
        rows = self._db.all(
            "SELECT status, due_date, COALESCE(estimate_hours, 1) AS weight FROM tasks WHERE project_id = ? AND parent_id IS NULL",
            (project_id,),
        )
        live = [r for r in rows if r["status"] != "cancelled"]
        total = sum(r["weight"] for r in live)
        done = sum(r["weight"] for r in live if r["status"] == "done")
        now = today()
        return {
            "total": len(live),
            "done": sum(r["status"] == "done" for r in live),
            "in_progress": sum(r["status"] in ("in_progress", "review") for r in live),
            "blocked": sum(r["status"] == "blocked" for r in live),
            "overdue": sum(bool(r["due_date"] and r["due_date"] < now and r["status"] != "done") for r in live),
            "progress": round(100 * done / total) if total else 0,
        }

    def timeline(self, project_id: str) -> dict[str, Any]:
        project = self.get(project_id)
        tasks = {t["id"]: t for t in self.tasks(project_id) if not t["parent_id"] and t["status"] != "cancelled"}
        depends = {key: [d for d in t["depends_on"] if d in tasks] for key, t in tasks.items()}
        start = date.fromisoformat(project["start_date"] or project["created_at"][:10])
        slots = schedule_plan(tasks, depends, start)
        end = max((s.finish for s in slots.values()), default=start)
        late = bool(project["due_date"] and end.isoformat() > project["due_date"])
        return {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "due_date": project["due_date"],
            "late": late,
            "tasks": [
                {
                    "id": key,
                    "title": tasks[key]["title"],
                    "status": tasks[key]["status"],
                    "agent_id": tasks[key]["agent_id"],
                    "start": slot.start.isoformat(),
                    "finish": slot.finish.isoformat(),
                    "slack": slot.slack,
                    "critical": slot.critical,
                    "depends_on": depends[key],
                }
                for key, slot in slots.items()
            ],
        }

    def health(self, project_id: str) -> dict[str, Any]:
        """Retrasos y riesgos calculados con datos, no con opiniones."""
        tasks = self.tasks(project_id)
        live = [t for t in tasks if t["status"] not in CLOSED]
        soon = (date.fromisoformat(today()) + timedelta(days=3)).isoformat()
        timeline = self.timeline(project_id)
        ready = [t for t in live if not t["waiting_for"] and t["status"] in ("todo", "backlog")]
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        problems = []
        problems += [f"Vencida desde el {human_date(t['due_date'])}: {t['title']}" for t in live if t["overdue"]]
        problems += [f"Bloqueada: {t['title']}" for t in live if t["status"] == "blocked"]
        problems += [
            f"«{t['title']}» vence el {human_date(t['due_date'])} y aún espera a: {', '.join(t['waiting_for'])}"
            for t in live
            if t["due_date"] and today() <= t["due_date"] <= soon and t["waiting_for"]
        ]
        if timeline["late"]:
            problems.append(
                f"Al ritmo estimado terminaría el {human_date(timeline['end'])}, después de la entrega ({human_date(timeline['due_date'])})"
            )
        return {
            "summary": self.summary(project_id),
            "problems": problems,
            "next": [
                {"id": t["id"], "title": t["title"], "priority": t["priority"], "agent_id": t["agent_id"]}
                for t in sorted(ready, key=lambda t: (order[t["priority"]], t["due_date"] or "9999"))[:5]
            ],
            "state": "retrasado" if any(t["overdue"] for t in live) or timeline["late"] else "atención" if problems else "en plazo",
            "forecast": timeline["end"],
        }

    def history(self, project_id: str, limit: int = 100) -> Rows:
        self.get(project_id)
        return [
            {**r, "data": loads(r["data"], {})}
            for r in self._db.all("SELECT * FROM events WHERE project_id = ? ORDER BY id DESC LIMIT ?", (project_id, limit))
        ]

    # ── De una instrucción a un proyecto ─────────────────────────────
    async def propose(self, instruction: str, agents: Rows, context: str = "") -> ProjectPlan:
        roster = "; ".join(f"{a['id']} ({a['role']})" for a in agents)
        request = f"Instrucción: {instruction}" + (f"\n\nContexto conocido:\n{context}" if context else "")
        plan = await self._models.structured(
            "planner",
            [Message("system", PLAN_PROMPT.format(today=today(), agents=roster)), Message("user", request)],
            ProjectPlan,
            priority=INTERACTIVE,
        )
        valid = {a["id"] for a in agents}
        for task in plan.tasks:
            task.agent = task.agent if task.agent in valid else ""
        return plan

    def create_from_plan(self, plan: ProjectPlan, *, due_date: str | None = None, actor: str = "user") -> dict[str, Any]:
        agents = sorted({t.agent for t in plan.tasks if t.agent})
        with self._db.tx():
            project = self.create(
                ProjectIn(
                    name=plan.name,
                    description=plan.description,
                    objectives=plan.objectives,
                    start_date=today(),
                    due_date=due_date,
                    agents=agents,
                ),
                actor,
            )
            ids: Strings = []
            for item in plan.tasks:
                task = self.create_task(
                    project["id"],
                    TaskIn(
                        title=item.title,
                        description=item.description,
                        priority=item.priority,
                        agent_id=item.agent or None,
                        estimate_hours=item.estimate_hours,
                        depends_on=[ids[d - 1] for d in item.depends_on],
                    ),
                    actor,
                )
                ids.append(task["id"])
                for subtask in item.subtasks:
                    self.create_task(project["id"], TaskIn(title=subtask[:200], parent_id=task["id"]), actor)
        self._bus.emit(
            "project.planned",
            f"Plan aplicado: {amount(len(ids), 'tarea')} en «{plan.name}»",
            actor=actor,
            project_id=project["id"],
            category="decision",
        )
        return self.get(project["id"])

    # ── Informe ──────────────────────────────────────────────────────
    @staticmethod
    def report_stamp() -> str:
        return local_now().strftime("%Y%m%d-%H%M%S")

    def report(self, project_id: str) -> str:
        """Informe en Markdown hecho solo con datos registrados."""
        project, health, timeline = self.get(project_id), self.health(project_id), self.timeline(project_id)
        tasks = self.tasks(project_id)
        s = health["summary"]
        lines = [
            f"# Informe del proyecto: {project['name']}",
            "",
            f"Generado el {today()} · Estado: **{PROJECT_NAMES[project['status']]}** · Situación: **{health['state']}** · Avance: **{s['progress']} %**",
            "",
            project["description"],
            "",
        ]
        if project["objectives"]:
            lines += ["## Objetivos", "", *[f"- {o}" for o in project["objectives"]], ""]
        lines += [
            "## Resumen",
            "",
            "| Total | Hechas | En curso | Bloqueadas | Vencidas | Fin previsto | Fecha límite |",
            "|---|---|---|---|---|---|---|",
            f"| {s['total']} | {s['done']} | {s['in_progress']} | {s['blocked']} | {s['overdue']} | {timeline['end']} | {project['due_date'] or '—'} |",
            "",
        ]
        if health["problems"]:
            lines += ["## Riesgos y retrasos", "", *[f"- {p}" for p in health["problems"]], ""]
        if tasks:
            critical = {t["id"] for t in timeline["tasks"] if t["critical"]}
            lines += ["## Tareas", "", "| Tarea | Estado | Prioridad | Responsable | Vence | Crítica |", "|---|---|---|---|---|---|"]
            for t in tasks:
                name = f"↳ {t['title']}" if t["parent_id"] else t["title"]
                lines.append(
                    f"| {name.replace('|', '/')} | {STATUS_NAMES[t['status']]} | {PRIORITY_NAMES[t['priority']]} | "
                    f"{t['agent_id'] or 'Tú'} | {t['due_date'] or '—'} | {'sí' if t['id'] in critical else ''} |"
                )
            lines.append("")
        results = [t for t in tasks if t["result"].strip()]
        if results or project["results"].strip():
            lines += ["## Resultados", ""]
            if project["results"].strip():
                lines += [project["results"].strip(), ""]
            for t in results:
                lines += [f"### {t['title']}", "", t["result"].strip()[:3000], ""]
        files = self._db.all("SELECT title, path, kind, agent_id FROM artifacts WHERE project_id = ? ORDER BY created_at", (project_id,))
        if files:
            lines += ["## Archivos", "", *[f"- {f['title']} ({f['kind']}, {f['agent_id']}): `{f['path']}`" for f in files], ""]
        decisions = self._db.all(
            "SELECT ts, message FROM events WHERE project_id = ? AND category = 'decision' ORDER BY id DESC LIMIT 20", (project_id,)
        )
        if decisions:
            lines += ["## Decisiones", "", *[f"- {d['ts'][:10]}: {d['message']}" for d in reversed(decisions)], ""]
        return "\n".join(lines).strip() + "\n"
