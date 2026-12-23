"""Confirmación humana. Cada petición queda ligada a la acción exacta que se mostró."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import timedelta
from typing import Any

from ..core.db import Database, Row
from ..core.errors import Conflict, Invalid, NotFound
from ..core.events import EventBus
from ..core.notifications import Notifier
from ..core.redact import redact_data
from ..core.settings import SettingsStore
from ..core.util import dumps, iso, loads, new_id, now_iso, utcnow

OPEN_RUN = ("queued", "planning", "awaiting_plan", "running", "waiting_approval", "paused")


Rows = list[dict[str, Any]]


def fingerprint(*parts: Any) -> str:
    return hashlib.sha256(dumps(parts).encode()).hexdigest()


def present(row: Row) -> dict[str, Any]:
    return {**row, "args": loads(row["args"], {}), "preview": loads(row["preview"]), "scopes": loads(row["scopes"], [])}


class ApprovalService:
    def __init__(self, db: Database, bus: EventBus, settings: SettingsStore, notifier: Notifier):
        self._db = db
        self._bus = bus
        self._settings = settings
        self._notifier = notifier
        self._waiters: dict[str, asyncio.Event] = {}

    def get(self, approval_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if not row:
            raise NotFound("Esa autorización no existe")
        return present(row)

    def list(self, status: str | None = "pending", limit: int = 100) -> Rows:
        where, params = ("WHERE a.status = ?", (status, limit)) if status else ("", (limit,))
        return [
            present(row)
            for row in self._db.all(
                f"SELECT a.*, r.title AS run_title, r.kind AS run_kind, r.conversation_id FROM approvals a "
                f"LEFT JOIN runs r ON r.id = a.run_id {where} ORDER BY a.created_at DESC LIMIT ?",
                params,
            )
        ]

    def find(self, *, run_id: str | None, task_id: str | None, tool: str, args_hash: str) -> dict[str, Any] | None:
        """Petición ya existente para la misma acción (tras reanudar, no se pregunta dos veces)."""
        row = self._db.one(
            "SELECT * FROM approvals WHERE run_id IS ? AND task_id IS ? AND tool = ? AND args_hash = ? "
            "AND status IN ('pending', 'approved') AND id NOT IN "
            "(SELECT approval_id FROM tool_calls WHERE approval_id IS NOT NULL) ORDER BY created_at DESC LIMIT 1",
            (run_id, task_id, tool, args_hash),
        )
        return present(row) if row else None

    def find_plan(self, run_id: str, args_hash: str) -> dict[str, Any] | None:
        row = self._db.one(
            "SELECT * FROM approvals WHERE run_id = ? AND kind = 'plan' AND args_hash = ? AND status IN ('pending', 'approved') "
            "ORDER BY created_at DESC LIMIT 1",
            (run_id, args_hash),
        )
        return present(row) if row else None

    def replace(self, approval_id: str, *, title: str, args: dict[str, Any], args_hash: str, preview: dict[str, Any]) -> None:
        """Lo que se va a aprobar ha cambiado (p. ej. has editado el plan): la petición pasa a referirse a la versión nueva."""
        self._db.execute(
            "UPDATE approvals SET title = ?, args = ?, args_hash = ?, preview = ? WHERE id = ? AND status = 'pending'",
            (title, dumps(redact_data(args)), args_hash, dumps(redact_data(preview)), approval_id),
        )

    def request(
        self,
        *,
        tool: str,
        level: int,
        title: str,
        args: dict[str, Any],
        args_hash: str,
        agent_id: str,
        run_id: str | None = None,
        task_id: str | None = None,
        automation_run_id: str | None = None,
        reason: str = "",
        preview: dict[str, Any] | None = None,
        scopes: tuple[str, ...] = ("once",),
        kind: str = "tool",
        project_id: str | None = None,
    ) -> dict[str, Any]:
        now, approval_id = utcnow(), new_id("apr")
        row = {
            "id": approval_id,
            "kind": kind,
            "run_id": run_id,
            "task_id": task_id,
            "automation_run_id": automation_run_id,
            "agent_id": agent_id,
            "tool": tool,
            "level": level,
            "title": title,
            "reason": reason,
            "args": dumps(redact_data(args)),
            "args_hash": args_hash,
            "preview": dumps(redact_data(preview)),
            "scopes": dumps(list(scopes)),
            "status": "pending",
            "created_at": iso(now),
            "expires_at": iso(now + timedelta(hours=self._settings.permissions.approval_hours)),
        }
        self._db.insert("approvals", row)
        self._bus.emit(
            "approval.requested",
            f"Necesita tu autorización: {title}",
            level="warning",
            actor=agent_id,
            run_id=run_id,
            project_id=project_id,
            data={"approval_id": row["id"], "tool": tool, "level": level},
        )
        if kind != "automation":  # las automatizaciones mandan su propio aviso
            self._notifier.banner("Espera tu visto bueno al plan" if kind == "plan" else "Necesita tu permiso", title)
        return self.get(approval_id)

    def decide(self, approval_id: str, approve: bool, *, scope: str = "once", note: str = "") -> dict[str, Any]:
        approval = self.get(approval_id)
        if approval["status"] != "pending":
            raise Conflict("Esa autorización ya estaba resuelta", details={"status": approval["status"]})
        if approve and scope not in approval["scopes"]:
            raise Invalid("Ese alcance no está permitido para esta acción")
        status = "approved" if approve else "denied"
        with self._db.tx():
            changed = self._db.execute(
                "UPDATE approvals SET status = ?, scope = ?, note = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                (status, scope if approve else None, note[:500], now_iso(), approval_id),
            )
            if not changed:
                raise Conflict("Esa autorización ya estaba resuelta")
            if approve and scope == "run" and approval["run_id"]:
                target = (approval["preview"] or {}).get("target", "*")
                self._db.insert(
                    "grants",
                    {
                        "id": new_id("grt"),
                        "run_id": approval["run_id"],
                        "tool": approval["tool"],
                        "target": target,
                        "approval_id": approval_id,
                        "created_at": now_iso(),
                    },
                )
        verb = "Autorizado" if approve else "Rechazado"
        extent = " (toda la misión)" if approve and scope == "run" else ""
        self._bus.emit(
            "approval.resolved",
            f"{verb}{extent}: {approval['title']}",
            actor="user",
            run_id=approval["run_id"],
            category="decision",
            data={"approval_id": approval_id, "status": status, "scope": scope, "note": note[:500]},
        )
        self._wake(approval_id)
        return self.get(approval_id)

    async def wait(self, approval_id: str) -> dict[str, Any]:
        event = self._waiters.setdefault(approval_id, asyncio.Event())
        try:
            while (approval := self.get(approval_id))["status"] == "pending":
                event.clear()
                await event.wait()
            return approval
        finally:
            self._waiters.pop(approval_id, None)

    def _wake(self, approval_id: str) -> None:
        if event := self._waiters.get(approval_id):
            event.set()

    def expire(self) -> int:
        rows = self._db.all("SELECT id, title, run_id FROM approvals WHERE status = 'pending' AND expires_at < ?", (now_iso(),))
        for row in rows:
            self._db.execute("UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?", (now_iso(), row["id"]))
            self._bus.emit("approval.expired", f"Autorización caducada: {row['title']}", level="warning", run_id=row["run_id"])
            self._wake(row["id"])
        return len(rows)

    def cancel_for(self, *, run_id: str | None = None, automation_run_id: str | None = None) -> None:
        column, value = ("run_id", run_id) if run_id else ("automation_run_id", automation_run_id)
        rows = self._db.all(f"SELECT id FROM approvals WHERE status = 'pending' AND {column} = ?", (value,))
        for row in rows:
            self._db.execute("UPDATE approvals SET status = 'cancelled', decided_at = ? WHERE id = ?", (now_iso(), row["id"]))
            self._bus.emit("approval.resolved", persist=False, run_id=run_id, data={"approval_id": row["id"], "status": "cancelled"})
            self._wake(row["id"])
