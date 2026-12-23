"""Conversación: hilos independientes, respuesta en directo, herramientas, citas y aprendizaje."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from ..agents.control import Limits, RunControl
from ..agents.registry import mentions
from ..agents.runner import without_name
from ..core.errors import BudgetExceeded, Conflict, Invalid, JarvisError, NotFound, RunCancelled, Unavailable
from ..core.util import clip, dumps, loads, new_id, now_iso, one_line, strip_accents
from ..llm.base import Message
from ..llm.gateway import BACKGROUND, INTERACTIVE
from ..tools.registry import SourceRegistry
from ..tools.workspace import Workspace
from .context import build

if TYPE_CHECKING:
    from ..core.services import Services

log = logging.getLogger("jarvis.chat")

DEFAULT_TITLE = "Nueva conversación"
DATA_FILES = {".csv", ".tsv", ".xlsx", ".xls", ".json", ".parquet", ".db", ".sqlite", ".sqlite3", ".py", ".js", ".ts", ".sql"}
SUMMARIZE = """Resume la conversación para poder continuarla sin releerla. Conserva: objetivos del usuario, decisiones, datos concretos (cifras, nombres, fechas), archivos mencionados y lo que quedó pendiente. Máximo 250 palabras, en español, sin comentarios tuyos."""

NAME = """Pones nombre a las conversaciones de un chat para encontrarlas después en una lista. Di de qué trata el mensaje del usuario en 2 a 6 palabras, con sus propias palabras. No contestes al mensaje."""


class Title(BaseModel):
    title: str = Field(description="De qué trata el mensaje, en 2 a 6 palabras", max_length=60)


Rows = list[dict[str, Any]]
Strings = list[str]
Anything = list[Any]


_CODE = re.compile(r"(```.*?(?:```|$)|`[^`\n]*`)", re.S)
_CITE = re.compile(r"(?:[ \t]+|(?<![\w\])]))\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\](?!\()")


_UNDECIDED = re.compile(r"(?i)(?:^|,)[ \t]*(?:se[ñn]or[ \t]+)?\w{0,9}[ \t]*$")  # aún podría acabar en «, JARVIS»


def without_phantoms(text: str, known: set[int]) -> str:
    """Quita las citas a fuentes que no existen: un modelo pequeño a veces numera por costumbre."""

    def keep(match: re.Match[str]) -> str:
        return match[0] if known.issuperset(int(n) for n in match[1].split(",")) else ""

    return "".join(part if i % 2 else _CITE.sub(keep, part) for i, part in enumerate(_CODE.split(text)))


class ChatService:
    def __init__(self, services: Services):
        self._s = services
        self._db = services.db
        self._bus = services.bus
        self._controls: dict[str, RunControl] = {}
        self._jobs: dict[str, asyncio.Task[None]] = {}

    # ── Conversaciones ───────────────────────────────────────────────
    def create(self, *, agent_id: str = "jarvis", project_id: str | None = None, private: bool = False, title: str = "") -> dict[str, Any]:
        self._s.agents.usable(agent_id)
        if project_id:
            self._s.projects.get(project_id)
        conversation_id, now = new_id("cnv"), now_iso()
        self._db.insert(
            "conversations",
            {
                "id": conversation_id,
                "title": title.strip()[:120] or DEFAULT_TITLE,
                "title_locked": int(bool(title.strip())),
                "agent_id": agent_id,
                "project_id": project_id,
                "private": int(private),
                "created_at": now,
                "updated_at": now,
            },
        )
        return self.conversation(conversation_id)

    def conversation(self, conversation_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        if not row:
            raise NotFound("Esa conversación no existe")
        return {**row, "private": bool(row["private"]), "archived": bool(row["archived"]), "title_locked": bool(row["title_locked"])}

    def list(self, *, text: str = "", archived: bool = False, project_id: str | None = None, limit: int = 100) -> Rows:
        clauses: Strings = ["c.archived = ?"]
        params: Anything = [int(archived)]
        if text.strip():
            clauses.append(
                "(instr(lower(c.title), lower(?)) > 0 OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id "
                "AND instr(lower(m.content), lower(?)) > 0))"
            )
            params += [text.strip(), text.strip()]
        if project_id:
            clauses.append("c.project_id = ?")
            params.append(project_id)
        return [
            {**r, "private": bool(r["private"]), "archived": bool(r["archived"])}
            for r in self._db.all(
                f"SELECT c.id, c.title, c.agent_id, c.project_id, c.private, c.archived, c.created_at, c.updated_at, "
                f"(SELECT COUNT(*) FROM messages WHERE conversation_id = c.id) AS messages, "
                f"(SELECT substr(content, 1, 140) FROM messages WHERE conversation_id = c.id ORDER BY seq DESC LIMIT 1) AS preview, "
                f"EXISTS (SELECT 1 FROM messages WHERE conversation_id = c.id AND status = 'streaming') AS busy "
                f"FROM conversations c WHERE {' AND '.join(clauses)} ORDER BY c.updated_at DESC LIMIT ?",
                (*params, limit),
            )
        ]

    def detail(self, conversation_id: str) -> dict[str, Any]:
        rows = self._db.all("SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq", (conversation_id,))
        return {**self.conversation(conversation_id), "items": [self._message(r) for r in rows]}

    @staticmethod
    def _message(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "meta": loads(row["meta"], {})}

    def message(self, message_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM messages WHERE id = ?", (message_id,))
        if not row:
            raise NotFound("Ese mensaje no existe")
        return self._message(row)

    def update(self, conversation_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        self.conversation(conversation_id)
        row = {k: v for k, v in changes.items() if k in ("title", "agent_id", "project_id", "private", "archived")}
        if "title" in row:
            row["title"] = str(row["title"]).strip()[:120]
            if not row["title"]:
                raise Invalid("El título no puede quedar vacío")
            row["title_locked"] = 1
        if "agent_id" in row:
            self._s.agents.usable(row["agent_id"])
        if row.get("project_id"):
            self._s.projects.get(row["project_id"])
        for flag in ("private", "archived"):
            if flag in row:
                row[flag] = int(bool(row[flag]))
        self._db.update("conversations", conversation_id, row)
        self._changed(conversation_id)
        return self.conversation(conversation_id)

    def delete(self, conversation_id: str) -> None:
        """Borra el hilo y también lo que quedó de él en el registro de ejecuciones."""
        self.conversation(conversation_id)
        if any(
            self._db.one("SELECT 1 AS yes FROM runs WHERE id = ? AND conversation_id = ?", (run_id, conversation_id))
            for run_id in self._jobs
        ):
            raise Conflict("Detén antes la respuesta en curso")
        with self._db.tx():
            self._db.execute("DELETE FROM runs WHERE conversation_id = ? AND kind = 'chat'", (conversation_id,))
            self._db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        self._bus.emit("chat.deleted", "Conversación eliminada", actor="user", data={"conversation_id": conversation_id})

    def _changed(self, conversation_id: str) -> None:
        self._bus.emit(
            "chat.conversation",
            persist=False,
            data={"conversation": {k: v for k, v in self.conversation(conversation_id).items() if k not in ("summary", "summary_until")}},
        )

    # ── Envío ────────────────────────────────────────────────────────
    def send(
        self, conversation_id: str, text: str, *, agent_id: str | None = None, documents: Strings | None = None, voice: bool = False
    ) -> dict[str, Any]:
        conversation = self.conversation(conversation_id)
        text, documents = text.strip(), documents or []
        if not text and documents:
            text = "Analiza el documento adjunto y dime lo más importante."
        if not text:
            raise Invalid("Escribe un mensaje")
        if len(text) > 60_000:
            raise Invalid("El mensaje es demasiado largo: adjúntalo como documento")
        if self._db.one("SELECT 1 AS yes FROM messages WHERE conversation_id = ? AND status = 'streaming'", (conversation_id,)):
            raise Conflict("Espera a que termine la respuesta en curso o detenla")
        chosen = agent_id or mentions(text, self._s.agents.list()) or conversation["agent_id"]
        agent = self._s.agents.usable(chosen)
        attachments = [{k: d[k] for k in ("id", "title", "filename", "size")} for d in (self._s.knowledge.get(i) for i in documents)]
        user = self._add(conversation_id, "user", text, meta={"attachments": attachments, "voice": voice} if attachments or voice else {})
        return self._respond(conversation, user, agent)

    def regenerate(self, message_id: str) -> dict[str, Any]:
        """Repite la última respuesta. La anterior se sustituye."""
        old = self.message(message_id)
        rows = self._db.all("SELECT * FROM messages WHERE conversation_id = ? ORDER BY seq DESC LIMIT 2", (old["conversation_id"],))
        if (
            old["role"] != "assistant"
            or len(rows) < 2
            or rows[0]["id"] != message_id
            or rows[1]["role"] != "user"
            or old["status"] == "streaming"
        ):
            raise Conflict("Solo se puede repetir la última respuesta")
        self._db.execute("DELETE FROM messages WHERE id = ?", (message_id,))
        return self._respond(
            self.conversation(old["conversation_id"]), self._message(rows[1]), self._s.agents.usable(old["agent_id"] or "jarvis")
        )

    def _respond(self, conversation: dict[str, Any], user: dict[str, Any], agent: dict[str, Any]) -> dict[str, Any]:
        run_id, now = new_id("run"), now_iso()
        limits = Limits(llm_calls=agent["max_steps"] + 6, tool_calls=60, tokens=300_000, minutes=20)
        self._db.insert(
            "runs",
            {
                "id": run_id,
                "kind": "chat",
                "title": one_line(user["content"], 80),
                "goal": user["content"][:4000],
                "agent_id": agent["id"],
                "status": "running",
                "project_id": conversation["project_id"],
                "conversation_id": conversation["id"],
                "budget": dumps(asdict(limits)),
                "workspace": f"conversaciones/{conversation['id']}",
                "created_at": now,
                "started_at": now,
                "updated_at": now,
            },
        )
        assistant = self._add(conversation["id"], "assistant", "", agent_id=agent["id"], run_id=run_id, status="streaming")
        control = self._controls[run_id] = RunControl(limits)
        self._jobs[run_id] = asyncio.get_running_loop().create_task(
            self._answer(conversation, user, assistant, agent, run_id, control), name=f"chat:{run_id}"
        )
        self._changed(conversation["id"])
        return {"user": user, "assistant": assistant, "run_id": run_id}

    def _add(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        agent_id: str | None = None,
        run_id: str | None = None,
        status: str = "complete",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        message_id, now = new_id("msg"), now_iso()
        with self._db.tx():
            self._db.insert(
                "messages",
                {
                    "id": message_id,
                    "conversation_id": conversation_id,
                    "role": role,
                    "content": content,
                    "agent_id": agent_id,
                    "run_id": run_id,
                    "status": status,
                    "meta": dumps(meta or {}),
                    "created_at": now,
                },
            )
            self._db.update("conversations", conversation_id, {"updated_at": now})
        message = self.message(message_id)
        self._bus.emit("chat.message", persist=False, run_id=run_id, data={"message": message})
        return message

    def _finish(self, message_id: str, content: str, status: str, meta: dict[str, Any]) -> None:
        self._db.update("messages", message_id, {"content": content, "status": status, "meta": dumps(meta)})
        self._bus.emit("chat.message", persist=False, data={"message": self.message(message_id)})

    # ── Control ──────────────────────────────────────────────────────
    def control(self, run_id: str | None) -> RunControl | None:
        return self._controls.get(run_id or "")

    def stop(self, run_id: str) -> None:
        control = self._controls.get(run_id)
        if control is None:
            raise Conflict("Esa respuesta ya había terminado")
        control.cancel()
        self._s.approvals.cancel_for(run_id=run_id)

    async def wait(self, run_id: str) -> None:
        if job := self._jobs.get(run_id):
            await asyncio.wait({job})

    async def shutdown(self) -> None:
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.wait(jobs, timeout=10)

    def recover(self) -> None:
        """Respuestas que estaban a medias cuando se cerró JARVIS."""
        for row in self._db.all("SELECT id, content, run_id FROM messages WHERE status = 'streaming'"):
            self._finish(
                row["id"],
                row["content"] or "La respuesta se interrumpió porque JARVIS se cerró.",
                "error",
                {"error": "Interrumpida al cerrarse JARVIS"},
            )
        self._db.execute(
            "UPDATE runs SET status = 'failed', error = 'Interrumpida al cerrarse JARVIS', finished_at = ? "
            "WHERE kind = 'chat' AND status IN ('running', 'waiting_approval')",
            (now_iso(),),
        )

    # ── Respuesta ────────────────────────────────────────────────────
    async def _answer(
        self,
        conversation: dict[str, Any],
        user: dict[str, Any],
        assistant: dict[str, Any],
        agent: dict[str, Any],
        run_id: str,
        control: RunControl,
    ) -> None:
        message_id, buffer, sent = assistant["id"], "", 0
        sources = SourceRegistry()
        meta: dict[str, Any] = {}
        status, error_text = "complete", ""

        def on_text(delta: str) -> None:
            nonlocal buffer, sent
            buffer += delta
            if _UNDECIDED.search(buffer):
                return
            delta = without_name(buffer)[sent:]
            sent += len(delta)
            self._bus.emit(
                "chat.delta",
                persist=False,
                run_id=run_id,
                data={"message_id": message_id, "conversation_id": conversation["id"], "text": delta},
            )

        def on_tools(_: str) -> None:
            # Lo escrito antes de usar una herramienta es una nota de progreso, no la respuesta.
            nonlocal buffer, sent
            buffer, sent = "", 0
            self._bus.emit(
                "chat.reset", persist=False, run_id=run_id, data={"message_id": message_id, "conversation_id": conversation["id"]}
            )

        def on_wait(active: bool) -> None:
            self._set_run(run_id, "waiting_approval" if active else "running")

        try:
            documents = await self._ready([a["id"] for a in user["meta"].get("attachments", [])], control)
            workspace = self._workspace(conversation)
            staged = {
                d["id"]: workspace.display(self._s.knowledge.stage(d["id"], workspace.root / "entrada"))
                for d in documents
                if Path(d["filename"]).suffix.lower() in DATA_FILES
            }
            tools = self._s.runner.offered(
                agent, exclude=frozenset({"memory_search", "memory_save", "memory_forget"}) if conversation["private"] else frozenset()
            )
            profile = self._s.models.profile(f"agent:{agent['id']}", self._s.runner.profile_of(agent))
            history = [
                m
                for m in self.detail(conversation["id"])["items"]
                if m["seq"] < user["seq"]
                and m["seq"] > conversation["summary_until"]
                and m["content"]
                and m["status"] in ("complete", "cancelled")
            ]
            files = workspace.listing(20)
            turn = await control.guard(
                build(
                    self._s,
                    conversation,
                    [{**m, "meta": dumps(m["meta"])} for m in history],
                    user,
                    sources=sources,
                    staged=staged,
                    documents=documents,
                    system=self._s.runner.system_prompt(agent, tools),
                    room=int((profile.num_ctx - profile.max_tokens) * 0.7),
                    tools=tools,
                    extra=f"Archivos en el espacio de trabajo: {', '.join(files)}." if files else "",
                )
            )
            meta["memories"] = [{"id": m["id"], "content": m["content"]} for m in turn.memories]
            ctx = self._s.runner.context(
                self._s,
                agent,
                tools,
                workspace=workspace,
                run_id=run_id,
                project_id=conversation["project_id"],
                conversation_id=conversation["id"],
                private=conversation["private"],
                sources=sources,
                on_wait=on_wait,
            )
            result = await self._s.runner.run(agent, ctx, control, turn.messages, on_text=on_text, on_tools=on_tools, priority=INTERACTIVE)
            text = result.text
            meta.update(model=result.model, tools=result.calls, steps=result.steps, forced=result.forced)
            if turn.older:
                self._s.spawn(self._summarize(conversation["id"], turn.older), "chat:resumen")
        except RunCancelled:
            status, text = "cancelled", buffer.strip() or "Respuesta detenida."
        except BudgetExceeded as error:
            status, text, error_text = "error", buffer.strip(), error.message
        except asyncio.CancelledError:
            self._close(message_id, run_id, buffer, "error", {**meta, "error": "Interrumpida al cerrarse JARVIS"}, control)
            raise
        except JarvisError as error:
            status, text, error_text = "error", buffer.strip(), error.message
            if isinstance(error, Unavailable):
                meta["hint"] = "models"
        except Exception as error:
            log.exception("Fallo al responder")
            status, text, error_text = "error", buffer.strip(), f"Error interno: {type(error).__name__}"
        finally:
            self._controls.pop(run_id, None)
            self._jobs.pop(run_id, None)
        text = without_phantoms(without_name(text), {s["n"] for s in sources.items})
        used = {int(n) for group in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", text) for n in group.split(",")}
        meta["sources"] = [s for s in sources.items if s["n"] in used]
        if error_text:
            meta["error"] = error_text
        self._close(message_id, run_id, text, status, meta, control)
        if status == "complete" and not conversation["private"]:
            self._s.spawn(self._learn(conversation, user), "chat:memoria")

    def _close(self, message_id: str, run_id: str, text: str, status: str, meta: dict[str, Any], control: RunControl) -> None:
        meta["usage"] = control.snapshot()
        final = {"complete": "completed", "cancelled": "cancelled", "error": "failed"}[status]
        self._db.update(
            "runs",
            run_id,
            {
                "status": final,
                "result": text,
                "error": meta.get("error"),
                "usage": dumps(control.snapshot()),
                "finished_at": now_iso(),
                "updated_at": now_iso(),
            },
        )
        self._finish(message_id, text, status, meta)
        if status == "error":
            self._bus.emit("chat.failed", f"No se pudo responder: {meta.get('error', '')}", level="error", run_id=run_id)

    def _set_run(self, run_id: str, status: str) -> None:
        self._db.update("runs", run_id, {"status": status, "updated_at": now_iso()})
        self._bus.emit("run.status", persist=False, run_id=run_id, data={"status": status, "reason": ""})

    def _workspace(self, conversation: dict[str, Any]) -> Workspace:
        base = self._s.config.workspaces_dir
        root = (
            self._s.projects.workspace(conversation["project_id"])
            if conversation["project_id"]
            else base / "conversaciones" / conversation["id"]
        )
        return Workspace(root, self._s.settings.permissions.read_folders, self._s.config.data_dir)

    async def _ready(self, ids: Strings, control: RunControl) -> Rows:
        """Espera a que los adjuntos estén indexados (como mucho dos minutos)."""
        documents = [self._s.knowledge.get(i) for i in ids]
        for _ in range(480):
            if all(d["status"] not in ("queued", "indexing") for d in documents):
                break
            await control.guard(asyncio.sleep(0.25))
            documents = [self._s.knowledge.get(i) for i in ids]
        return documents

    # ── Después de responder ─────────────────────────────────────────
    async def _learn(self, conversation: dict[str, Any], user: dict[str, Any]) -> None:
        current = self._db.one("SELECT title, title_locked, private FROM conversations WHERE id = ?", (conversation["id"],))
        if not current or current["private"]:
            return
        if not current["title_locked"] and current["title"] == DEFAULT_TITLE:
            title = await self._name(user["content"])
            self._db.execute("UPDATE conversations SET title = ? WHERE id = ? AND title_locked = 0", (title, conversation["id"]))
            if self._db.one("SELECT 1 AS yes FROM conversations WHERE id = ?", (conversation["id"],)):
                self._changed(conversation["id"])
        try:
            await self._s.memory.learn(user_text=user["content"], message_id=user["id"], project_id=conversation["project_id"])
        except JarvisError as error:
            log.info("Sin aprendizaje en este turno: %s", error.message)

    async def _name(self, text: str) -> str:
        """Título de la conversación. Si no comparte ni una palabra con el mensaje, no habla de él: vale más el propio mensaje."""

        def roots(words: str) -> set[str]:
            return {w[:5] for w in re.findall(r"\w{4,}", strip_accents(words).lower())}

        try:
            ask = [Message("system", NAME), Message("user", f"Mensaje del usuario:\n«{clip(text, 2000)}»")]
            made = await self._s.models.structured("memory", ask, Title, priority=BACKGROUND, repairs=1)
            title = one_line(made.title.strip(' .«»"'), 60)
        except JarvisError as error:
            log.info("Sin título para la conversación: %s", error.message)
            title = ""
        return title if roots(title) & roots(text) else one_line(text, 60)

    async def _summarize(self, conversation_id: str, older: Rows) -> None:
        """Condensa lo que ya no cabe para no perder el hilo en conversaciones largas."""
        conversation = self.conversation(conversation_id)
        transcript = "\n\n".join(f"{'USUARIO' if m['role'] == 'user' else 'JARVIS'}: {clip(m['content'], 2500)}" for m in older)
        previous = f"RESUMEN ANTERIOR\n{conversation['summary']}\n\n" if conversation["summary"] else ""
        try:
            completion = await self._s.models.chat(
                "memory", [Message("system", SUMMARIZE), Message("user", clip(previous + transcript, 24_000))], priority=BACKGROUND
            )
        except JarvisError as error:
            log.info("No se pudo resumir la conversación: %s", error.message)
            return
        if completion.content.strip():
            self._db.update(
                "conversations", conversation_id, {"summary": completion.content.strip()[:4000], "summary_until": older[-1]["seq"]}
            )

    def announce(self, run: dict[str, Any]) -> None:
        """Una misión lanzada desde el chat ha terminado: el resultado vuelve a la conversación."""
        if not self._db.one("SELECT 1 AS yes FROM conversations WHERE id = ?", (run["conversation_id"],)):
            return
        note = f"\n\n> {run['status_reason']}" if run["status_reason"] else ""
        text = run["result"] or f"No he podido completar la misión. {run['error'] or ''}".strip()
        self._add(
            run["conversation_id"],
            "assistant",
            text + note,
            agent_id="jarvis",
            run_id=run["id"],
            meta={
                "mission": {"id": run["id"], "title": run["title"], "status": run["status"]},
                "sources": run["options"].get("sources", []),
            },
        )
