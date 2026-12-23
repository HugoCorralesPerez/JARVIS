"""Estado general, métricas y registro de actividad. Todo sale de datos guardados: aquí no se estima nada."""

from __future__ import annotations

import time
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import psutil

from .util import ago, iso, loads, local_now, parse_iso, today, utcnow

if TYPE_CHECKING:
    from .services import Services

STARTED = time.time()

# Cómo se agrupa el registro en la pantalla de Actividad.
GROUPS: dict[str, str] = {
    "agents": "category IN ('run', 'agent', 'tool', 'artifact')",
    "decisions": "category IN ('decision', 'approval')",
    "errors": "level IN ('warning', 'error')",
    "automations": "category = 'automation'",
    "data": "category IN ('document', 'knowledge', 'memory', 'project', 'task')",
    "system": "category IN ('settings', 'model', 'system', 'chat', 'voice', 'backup')",
}


def percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


class Observer:
    def __init__(self, services: Services):
        self._s = services
        self._db = services.db
        psutil.cpu_percent(None)  # la primera lectura siempre es 0: se descarta

    # ── Command Center ───────────────────────────────────────────────
    def overview(self) -> dict[str, Any]:
        s, db = self._s, self._db
        tasks = s.projects.tasks(open_only=True)
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        tasks.sort(key=lambda t: (not t["overdue"], bool(t["waiting_for"]), t["due_date"] or "9999", order[t["priority"]]))
        week = (local_now().date() + timedelta(days=7)).isoformat()
        documents = {r["status"]: r["n"] for r in db.all("SELECT status, COUNT(*) AS n FROM documents GROUP BY status")}
        automations = db.all("SELECT id, name, enabled, next_run_at, last_status FROM automations")
        return {
            "agents": [{k: a[k] for k in ("id", "name", "role", "enabled", "activity")} for a in s.agents.list()],
            "runs": s.missions.list(status="active", limit=12) + s.missions.list(status="paused", limit=6),
            "approvals": s.approvals.list("pending"),
            "tasks": {
                "open": len(tasks),
                "overdue": sum(t["overdue"] for t in tasks),
                "week": sum(bool(t["due_date"] and t["due_date"] <= week) for t in tasks),
                "next": tasks[:8],
            },
            "projects": [p for p in s.projects.list() if p["status"] in ("active", "planning")][:8],
            "automations": {
                "total": len(automations),
                "enabled": sum(a["enabled"] for a in automations),
                "next": sorted((a for a in automations if a["enabled"] and a["next_run_at"]), key=lambda a: a["next_run_at"])[:4],
                "running": db.value("SELECT COUNT(*) FROM automation_runs WHERE status IN ('running', 'waiting_approval')"),
                "failed_day": db.value("SELECT COUNT(*) FROM automation_runs WHERE status = 'failed' AND started_at > ?", (ago(hours=24),)),
            },
            "knowledge": {
                "documents": sum(documents.values()),
                "processing": documents.get("queued", 0) + documents.get("indexing", 0),
                "errors": documents.get("error", 0),
                "chunks": db.value("SELECT COUNT(*) FROM chunks"),
            },
            "memory": s.memory.stats(),
            "unread": db.value("SELECT COUNT(*) FROM notifications WHERE read = 0"),
            "recent": self.events(limit=14)["items"],
            "today": self.today(),
        }

    def today(self) -> dict[str, Any]:
        start = iso(local_now().replace(hour=0, minute=0, second=0, microsecond=0))
        row = (
            self._db.one(
                "SELECT COUNT(*) AS calls, COALESCE(SUM(prompt_tokens + completion_tokens), 0) AS tokens FROM model_calls WHERE ts >= ?",
                (start,),
            )
            or {}
        )
        return {
            **row,
            "tools": self._db.value("SELECT COUNT(*) FROM tool_calls WHERE created_at >= ?", (start,)),
            "tasks_done": self._db.value("SELECT COUNT(*) FROM tasks WHERE completed_at >= ?", (start,)),
            "runs_done": self._db.value(
                "SELECT COUNT(*) FROM runs WHERE kind <> 'chat' AND status = 'completed' AND finished_at >= ?", (start,)
            ),
            "date": today(),
        }

    # ── Recursos ─────────────────────────────────────────────────────
    async def resources(self) -> dict[str, Any]:
        memory, disk = psutil.virtual_memory(), psutil.disk_usage(str(self._s.config.data_dir))
        process = psutil.Process()
        local = self._s.models.providers.get("ollama")
        models = await local.models() if local else []
        return {
            "cpu": psutil.cpu_percent(None),
            "cores": psutil.cpu_count(),
            "memory": {"total": memory.total, "used": memory.total - memory.available, "percent": memory.percent},
            "disk": {"total": disk.total, "free": disk.free},
            "process": {"memory": process.memory_info().rss, "uptime_s": int(time.time() - STARTED)},
            "models": [{"name": m.name, "memory": m.memory} for m in models if m.loaded],
            "queue": self._s.models.gate.queued,
        }

    # ── Métricas ─────────────────────────────────────────────────────
    def metrics(self, hours: int) -> dict[str, Any]:
        since = ago(hours=hours)
        calls = self._db.all(
            "SELECT ts, model, role, provider, prompt_tokens, completion_tokens, latency_ms, first_token_ms, load_ms, status FROM model_calls "
            "WHERE ts >= ? ORDER BY ts",
            (since,),
        )
        good = [c for c in calls if c["status"] == "ok"]
        speed = [
            c["completion_tokens"] / ((c["latency_ms"] - (c["first_token_ms"] or 0)) / 1000)
            for c in good
            if c["completion_tokens"] >= 16 and c["latency_ms"] - (c["first_token_ms"] or 0) > 50
        ]
        first = [c["first_token_ms"] for c in good if c["first_token_ms"] is not None]
        tools = self._db.all(
            "SELECT tool, COUNT(*) AS total, SUM(status = 'ok') AS ok, SUM(status = 'error') AS errors, SUM(status = 'denied') AS denied, "
            "AVG(duration_ms) AS avg_ms FROM tool_calls WHERE created_at >= ? GROUP BY tool ORDER BY total DESC LIMIT 12",
            (since,),
        )
        runs = {
            r["status"]: r["n"]
            for r in self._db.all(
                "SELECT status, COUNT(*) AS n FROM runs WHERE kind <> 'chat' AND created_at >= ? GROUP BY status", (since,)
            )
        }
        return {
            "hours": hours,
            "series": self._series(calls, hours),
            "calls": len(calls),
            "errors": sum(c["status"] == "error" for c in calls),
            "tokens": {"input": sum(c["prompt_tokens"] for c in calls), "output": sum(c["completion_tokens"] for c in calls)},
            "external_tokens": sum(c["prompt_tokens"] + c["completion_tokens"] for c in calls if c["provider"] == "external"),
            "first_token_ms": {"p50": percentile(first, 0.5), "p95": percentile(first, 0.95)},
            "tokens_per_second": {"p50": percentile(speed, 0.5), "p10": percentile(speed, 0.1)},
            "models": self._by(good, "model"),
            "roles": self._by(good, "role"),
            "tools": tools,
            "runs": runs,
            "agents": self._db.all(
                "SELECT agent_id, COUNT(*) AS total, SUM(status = 'completed') AS completed, SUM(status = 'failed') AS failed "
                "FROM run_tasks WHERE started_at >= ? GROUP BY agent_id ORDER BY total DESC",
                (since,),
            ),
        }

    @staticmethod
    def _by(calls: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for call in calls:
            groups.setdefault(call[key], []).append(call)
        return sorted(
            (
                {
                    key: name,
                    "calls": len(items),
                    "tokens": sum(c["prompt_tokens"] + c["completion_tokens"] for c in items),
                    "latency_p50": percentile([c["latency_ms"] for c in items], 0.5),
                    "latency_p95": percentile([c["latency_ms"] for c in items], 0.95),
                }
                for name, items in groups.items()
            ),
            key=lambda g: -g["tokens"],
        )

    @staticmethod
    def _series(calls: list[dict[str, Any]], hours: int) -> list[dict[str, Any]]:
        """Un punto por hora (hasta dos días) o por día, en hora local y sin saltarse los huecos vacíos."""
        hourly = hours <= 48
        step = timedelta(hours=1) if hourly else timedelta(days=1)

        def bucket(moment: Any) -> str:
            local = moment.astimezone(local_now().tzinfo)
            return f"{local:%Y-%m-%dT%H:00}" if hourly else f"{local:%Y-%m-%d}"

        points: dict[str, dict[str, Any]] = {}
        moment, now = utcnow() - timedelta(hours=hours) + step, utcnow()
        while moment <= now + timedelta(seconds=1):
            points[bucket(moment)] = {"t": bucket(moment), "input": 0, "output": 0, "calls": 0, "errors": 0}
            moment += step
        for call in calls:
            point = points.get(bucket(parse_iso(call["ts"])))
            if point:
                point["input"] += call["prompt_tokens"]
                point["output"] += call["completion_tokens"]
                point["calls"] += 1
                point["errors"] += call["status"] == "error"
        return list(points.values())

    # ── Registro ─────────────────────────────────────────────────────
    def events(
        self,
        *,
        group: str = "",
        text: str = "",
        run_id: str | None = None,
        project_id: str | None = None,
        before: int | None = None,
        limit: int = 60,
    ) -> dict[str, Any]:
        clauses: list[str] = [GROUPS.get(group, "1 = 1")]
        params: list[Any] = []
        if text.strip():
            clauses.append("instr(lower(message), lower(?)) > 0")
            params.append(text.strip())
        for column, value in (("run_id", run_id), ("project_id", project_id)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        if before:
            clauses.append("id < ?")
            params.append(before)
        rows = self._db.all(f"SELECT * FROM events WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT ?", (*params, limit + 1))
        return {"items": [{**r, "data": loads(r["data"], {})} for r in rows[:limit]], "more": len(rows) > limit}

    def tool_calls(
        self, *, agent_id: str = "", tool: str = "", status: str = "", level: int | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        clauses, params = ["1 = 1"], []
        for column, value in (("agent_id", agent_id), ("tool", tool), ("status", status), ("level", level)):
            if value not in ("", None):
                clauses.append(f"{column} = ?")
                params.append(value)
        rows = self._db.all(f"SELECT * FROM tool_calls WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT ?", (*params, limit))
        return [{**r, "args": loads(r["args"], {})} for r in rows]

    # ── Búsqueda global ──────────────────────────────────────────────
    def search(self, text: str) -> list[dict[str, str]]:
        """Para la paleta de comandos: encuentra por nombre en toda la aplicación."""
        text = text.strip()
        if len(text) < 2:
            return []
        like = "instr(lower({0}), lower(?)) > 0"
        found: list[dict[str, str]] = []

        def add(kind: str, sql: str, link: str) -> None:
            for row in self._db.all(f"{sql} LIMIT 5", (text,)):
                found.append({"kind": kind, "id": str(row["id"]), "title": row["title"], "link": link.format(**row)})

        add("project", f"SELECT id, name AS title FROM projects WHERE {like.format('name')} ORDER BY updated_at DESC", "/projects/{id}")
        add(
            "task",
            f"SELECT id, title, project_id FROM tasks WHERE {like.format('title')} ORDER BY updated_at DESC",
            "/projects/{project_id}?task={id}",
        )
        add("conversation", f"SELECT id, title FROM conversations WHERE {like.format('title')} ORDER BY updated_at DESC", "/chat/{id}")
        add(
            "document", f"SELECT id, title FROM documents WHERE {like.format('title')} ORDER BY updated_at DESC", "/knowledge?document={id}"
        )
        add("agent", f"SELECT id, name AS title FROM agents WHERE {like.format('name')} ORDER BY position", "/agents/{id}")
        add(
            "automation",
            f"SELECT id, name AS title FROM automations WHERE {like.format('name')} ORDER BY updated_at DESC",
            "/automation/{id}",
        )
        add(
            "run",
            f"SELECT id, title FROM runs WHERE kind <> 'chat' AND {like.format('title')} ORDER BY created_at DESC",
            "/activity/{id}",
        )
        add(
            "memory",
            f"SELECT id, content AS title FROM memories WHERE status = 'active' AND {like.format('content')} ORDER BY importance DESC",
            "/knowledge?view=memory&memory={id}",
        )
        return found
