"""Bucle de trabajo de un agente: razona, usa herramientas, observa y repite hasta entregar.

El estado (transcripción, llamadas pendientes, fuentes) se guarda tras cada paso, así que una ejecución
interrumpida continúa donde estaba. Los límites de pasos y el detector de repeticiones evitan bucles infinitos.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..core.db import Database
from ..core.errors import JarvisError
from ..core.events import EventBus
from ..core.redact import redact, redact_data
from ..core.settings import PartialProfile, SettingsStore
from ..core.util import CLIPPED, WEEKDAYS, clip, dumps, estimate_tokens, local_now, now_iso, one_line, plain
from ..llm.base import Message, OnText, ToolCall, ToolSpec
from ..llm.gateway import NORMAL, ModelGateway
from ..tools.executor import Outcome, ToolExecutor
from ..tools.registry import ToolContext, ToolRegistry
from .control import RunControl
from .registry import COMMON, AgentRegistry

log = logging.getLogger("jarvis.agents")

MAX_REPEATS = 2
MAX_CUTS = 2
CUT = (
    "Tu mensaje era demasiado largo y se ha cortado a la mitad: la herramienta no ha llegado a usarse y NO SE HA GUARDADO NADA. "
    "Repítela más corta, solo con lo imprescindible. Si aun así es mucho, repártelo en varios archivos, uno por mensaje."
)
CUT_HERE = "*(La respuesta se ha cortado aquí por larga.)*"
WRITERS = frozenset({"files_write", "document_create", "code_run"})  # su contenido va entero en un solo mensaje
MEMORY_TOOLS = frozenset({"memory_search", "memory_save", "memory_forget"})

SaveState = Callable[[dict[str, Any]], None]

_CODE = re.compile(r"(```.*?(?:```|$)|`[^`\n]*`)", re.S)
_OWN_NAME = re.compile(r"(?i)(^jar[a-z]*vis,[ \t]*|,[ \t]+(?:se[ñn]or[ \t]+)?jar[a-z]*vis\b(?=[ \t]*(?:[.,!?;:…\n]|$)))")
_ITSELF = re.compile(r"(?i)\b(?:soy|llam\w+|nombre|asistente)\b[^.!?\n]*$")
_CALL_MARKUP = re.compile(r"<tool_call>.*?(?:</tool_call>|$)|<function=[\w-]+>.*?(?:</function>|$)", re.S)


def without_name(text: str) -> str:
    """«Buenos días, JARVIS» → «Buenos días». Un modelo pequeño llama al usuario por su propio nombre, y pedirle que no lo haga no basta."""

    def drop(match: re.Match[str]) -> str:
        return match[0] if _ITSELF.search(match.string[: match.start()]) else ""

    clean = "".join(part if i % 2 else _OWN_NAME.sub(drop, part) for i, part in enumerate(_CODE.split(text)))
    return clean if clean[:1] == text[:1] else clean[:1].upper() + clean[1:]


def _told(arguments: dict[str, Any]) -> dict[str, Any]:
    """Un archivo ya escrito no se repite a medias en la conversación: el modelo acababa copiando el trozo, con hueco y todo."""
    where = f", ya guardadas en {arguments['path']}: para verlas, files_read" if "path" in arguments else ""
    return {
        key: f"{CLIPPED} {value.count(chr(10)) + 1} líneas{where}" if isinstance(value, str) and len(value) > 300 else value
        for key, value in arguments.items()
    }


def _size(messages: list[Message]) -> int:
    return sum(estimate_tokens(m.content) + sum(estimate_tokens(dumps(c.arguments)) for c in m.tool_calls) + 6 for m in messages)


@dataclass
class AgentResult:
    text: str
    steps: int
    calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    forced: bool = False  # se le acabaron los pasos antes de terminar por sí mismo


class AgentRunner:
    def __init__(
        self,
        db: Database,
        bus: EventBus,
        settings: SettingsStore,
        models: ModelGateway,
        registry: AgentRegistry,
        tools: ToolRegistry,
        executor: ToolExecutor,
    ):
        self._db = db
        self._bus = bus
        self._settings = settings
        self._models = models
        self._agents = registry
        self._tools = tools
        self._executor = executor

    # ── Preparación ──────────────────────────────────────────────────
    def offered(self, agent: dict[str, Any], exclude: frozenset[str] = frozenset()) -> list[str]:
        """Solo se le enseñan las herramientas que podría usar de verdad: ahorra contexto e intentos inútiles."""
        permissions, integrations = self._settings.permissions, self._settings.integrations
        if not self._settings.memory.enabled:
            exclude |= MEMORY_TOOLS
        names = []
        for name in agent["tools"]:
            if name not in self._tools or name in exclude:
                continue
            tool = self._tools.get(name)
            mode = permissions.tools.get(name) or permissions.levels[str(tool.level)]  # type: ignore[index]
            if mode == "deny" or (tool.integration and not getattr(integrations, tool.integration)):
                continue
            names.append(name)
        return names

    def system_prompt(self, agent: dict[str, Any], tools: list[str], extra: str = "") -> str:
        person = self._settings.general.user_name
        style = {"conciso": "Sé breve: ve al grano.", "equilibrado": "", "detallado": "Explica con detalle."}[
            self._settings.general.reply_style
        ]
        now = local_now()
        # Solo el día, no la hora: así el principio del mensaje no cambia y el modelo reutiliza su caché.
        facts = [f"Hoy es {WEEKDAYS[now.weekday()]} {now:%Y-%m-%d}."]
        facts.append(f"El usuario se llama {person}." if person else "No sabes cómo se llama el usuario: no le pongas nombre.")
        if any(t.startswith("web_") for t in agent["tools"]) and not any(t.startswith("web_") for t in tools):
            facts.append("Ahora mismo no tienes acceso a internet: la integración web está desactivada. Dilo si hace falta.")
        if agent["id"] == "jarvis":
            team = "; ".join(f"{a['id']}: {a['role']}" for a in self._agents.workers())
            facts.append(f"Tu equipo: {team}.")
        return "\n\n".join(p for p in (agent["instructions"], COMMON, style, " ".join(facts), extra) if p)

    def context(self, services: Any, agent: dict[str, Any], tools: list[str], **kwargs: Any) -> ToolContext:
        return ToolContext(services=services, agent_id=agent["id"], tools=frozenset(tools), max_level=agent["max_level"], **kwargs)

    @staticmethod
    def profile_of(agent: dict[str, Any]) -> PartialProfile:
        return PartialProfile.model_validate(agent["profile"])

    # ── Bucle ────────────────────────────────────────────────────────
    async def run(
        self,
        agent: dict[str, Any],
        ctx: ToolContext,
        control: RunControl,
        messages: list[Message] | None = None,
        *,
        state: dict[str, Any] | None = None,
        save: SaveState | None = None,
        on_text: OnText | None = None,
        on_tools: Callable[[str], None] | None = None,
        priority: int = NORMAL,
        max_steps: int | None = None,
        settle: Callable[[str], ToolCall | None] | None = None,
    ) -> AgentResult:
        """Trabaja hasta entregar. Con `state` continúa una ejecución anterior; `messages` añade indicaciones nuevas.

        `settle` mira la respuesta final y devuelve la llamada que le falta, si el agente ha escrito ahí lo que debía guardar.
        """
        transcript, steps, resumed = list(messages or []), 0, False
        pending: list[ToolCall] = []
        calls: list[dict[str, Any]] = []
        repeats: dict[str, int] = {}
        if state:
            transcript = [Message.from_dict(m) for m in state["messages"]] + transcript
            pending = [ToolCall(**c) for c in state["pending"]]
            steps, calls, repeats = (0 if messages else state["steps"]), state["calls"], ({} if messages else state["repeats"])
            resumed = bool(pending)
            if not ctx.sources.items:
                ctx.sources.items.extend(state["sources"])
        limit = max_steps or agent["max_steps"]
        specs = self._tools.specs(sorted(ctx.tools))
        override = self.profile_of(agent)
        model, nudged = "", False
        cuts = 0  # herramientas perdidas seguidas por no caber en un mensaje

        def persist() -> None:
            if save:
                save(
                    {
                        "messages": [m.to_dict() for m in transcript],
                        "pending": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in pending],
                        "steps": steps,
                        "calls": calls,
                        "repeats": repeats,
                        "sources": ctx.sources.items,
                    }
                )

        persist()
        try:
            while True:
                while pending:
                    await control.checkpoint()
                    call = pending[0]
                    outcome = await self._call(call, ctx, control, repeats, resumed)
                    resumed = False
                    pending.pop(0)
                    transcript.append(Message("tool", self._told(call, outcome), tool_call_id=call.id, tool_name=call.name))
                    calls.append(
                        {
                            "id": outcome.call_id,
                            "tool": call.name,
                            "about": one_line(str(call.arguments.get("path") or call.arguments.get("command") or ""), 120),
                            "status": outcome.status,
                            "summary": one_line(outcome.text, 160),
                        }
                    )
                    persist()
                await control.checkpoint()
                stuck = max(repeats.values(), default=0) > MAX_REPEATS + 1
                last = steps >= limit or stuck or cuts > MAX_CUTS
                if last:
                    transcript.append(
                        Message(
                            "user",
                            "Has agotado tus pasos. Entrega ahora tu mejor resultado con lo que ya tienes y di "
                            "con claridad qué ha quedado sin hacer. No uses más herramientas.",
                        )
                    )
                self._agents.set_activity(agent["id"], "thinking", run_id=ctx.run_id)
                offer = [] if last else specs
                messages, profile = self._ask(transcript, offer, self._wider(override, agent["id"]) if cuts else override, agent["id"])
                completion = await control.guard(
                    self._models.chat(
                        f"agent:{agent['id']}",
                        messages,
                        tools=offer or None,
                        on_text=on_text,
                        run_id=ctx.run_id,
                        override=profile,
                        priority=priority,
                    )
                )
                control.charge(completion)
                steps += 1
                model = completion.model
                if completion.tool_calls and not last:
                    transcript.append(Message("assistant", completion.content, tool_calls=completion.tool_calls))
                    pending, cuts = list(completion.tool_calls), 0
                    if on_tools:
                        on_tools(completion.content)
                    if completion.content.strip():
                        self.step(ctx, "think", one_line(completion.content, 120), {"text": completion.content}, completion.latency_ms)
                    persist()
                    continue
                if completion.cut_call and not last:
                    cuts += 1
                    if completion.content.strip():
                        transcript.append(Message("assistant", completion.content))
                    transcript.append(Message("user", CUT))
                    if on_tools:
                        on_tools(completion.content)
                    self.step(
                        ctx,
                        "error",
                        "No cabía en un mensaje y se ha perdido: lo repite más corto",
                        {"text": completion.content, "tokens": completion.completion_tokens},
                        completion.latency_ms,
                    )
                    persist()
                    continue
                text = without_name(_CALL_MARKUP.sub("", completion.content).strip())
                if text and completion.truncated:
                    text = f"{text}\n\n{CUT_HERE}"
                if not text and not nudged:
                    nudged = True
                    transcript.append(Message("user", "No has escrito nada. Da ahora tu respuesta final."))
                    continue
                if settle and not completion.truncated and (missing := settle(text)):
                    settle, pending = None, [missing]  # una sola vez, y con los mismos permisos que si la hubiera pedido él
                    transcript.append(Message("assistant", "", tool_calls=pending))
                    self.step(
                        ctx, "decision", f"Lo ha escrito en su respuesta: se guarda en {missing.arguments.get('path')}", {"text": text}
                    )
                    persist()
                    continue
                transcript.append(Message("assistant", text))
                persist()
                return AgentResult(text or "No he conseguido redactar una respuesta.", steps, calls, model, forced=last)
        finally:
            self._agents.set_activity(agent["id"], "idle")

    def _told(self, call: ToolCall, outcome: Outcome) -> str:
        """Lo que lee el modelo. Un fallo se dice sin rodeos: si no, da por hecho lo que no se ha hecho."""
        if outcome.ok or call.name not in self._tools or self._tools.get(call.name).level == 0:
            return outcome.text
        again = " Corrige los datos y repítelo; si no puedes, di claramente que no se ha hecho." if outcome.status == "error" else ""
        return f"NO SE HA HECHO. {outcome.text}{again}"

    async def _call(self, call: ToolCall, ctx: ToolContext, control: RunControl, repeats: dict[str, int], resumed: bool) -> Outcome:
        signature = f"{call.name}:{dumps(call.arguments)}"
        repeats[signature] = repeats.get(signature, 0) + 1
        if repeats[signature] > MAX_REPEATS:
            text = "Ya has hecho esta misma llamada varias veces con el mismo resultado. Cambia de enfoque o da tu respuesta final."
            self.step(ctx, "decision", f"Repetición frenada: {call.name}", {"tool": call.name, "times": repeats[signature]})
            return Outcome("error", text, code="repeated")
        if resumed and (halted := self._interrupted(call, ctx)):
            return Outcome(
                "error",
                "Esta acción quedó a medias por una interrupción. Comprueba en qué estado está todo antes de repetirla.",
                call_id=halted,
                code="interrupted",
            )
        tool = self._tools.get(call.name) if call.name in self._tools else None
        self._agents.set_activity(ctx.agent_id, "tool", run_id=ctx.run_id, detail=tool.title if tool else call.name)
        notify, asking = ctx.on_wait, False

        def waiting(active: bool) -> None:
            nonlocal asking
            asking = active
            self._agents.set_activity(ctx.agent_id, "waiting" if active else "tool", run_id=ctx.run_id, detail=tool.title if tool else "")
            if notify:
                notify(active)

        ctx.on_wait = waiting
        started = time.perf_counter()
        try:
            outcome = await control.guard(self._executor.execute(call, ctx), interruptible=lambda: asking)
        finally:
            ctx.on_wait = notify
        if outcome.ok and tool and tool.level in (1, 2):  # algo ha cambiado: volver a mirarlo o a probarlo ya no es repetirse
            for other in [s for s in repeats if s != signature]:
                del repeats[other]
        duration = self._db.value("SELECT duration_ms FROM tool_calls WHERE id = ?", (outcome.call_id,)) or 0
        control.charge_tool(duration)
        self.step(
            ctx,
            "tool" if outcome.ok else "error",
            tool.title if tool else call.name,
            {"tool": call.name, "call_id": outcome.call_id, "status": outcome.status, "result": clip(outcome.text, 1500)},
            int((time.perf_counter() - started) * 1000),
        )
        return outcome

    def _interrupted(self, call: ToolCall, ctx: ToolContext) -> str | None:
        """Tras un corte, lo que modifica archivos o ejecuta procesos no se repite a ciegas."""
        row = self._db.one(
            "SELECT id, level, status FROM tool_calls WHERE run_id IS ? AND task_id IS ? AND tool = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (ctx.run_id, ctx.task_id, call.name),
        )
        return row["id"] if row and row["status"] == "interrupted" and row["level"] >= 2 else None

    # ── Contexto ─────────────────────────────────────────────────────
    def _wider(self, override: PartialProfile, agent_id: str) -> PartialProfile:
        """Tras un corte, el doble de sitio para la respuesta si la ventana lo permite."""
        profile = self._models.profile(f"agent:{agent_id}", override)
        return override.model_copy(update={"max_tokens": max(profile.max_tokens, min(2 * profile.max_tokens, profile.num_ctx // 2))})

    def _ask(
        self, transcript: list[Message], specs: list[ToolSpec], override: PartialProfile, agent_id: str
    ) -> tuple[list[Message], PartialProfile]:
        """Lo que se envía: la conversación que cabe y, a quien puede escribir un archivo, el hueco que sobra para hacerlo de una vez."""
        profile = self._models.profile(f"agent:{agent_id}", override)
        room = (
            profile.num_ctx
            - profile.reply_room
            - 300
            - estimate_tokens(dumps([s.parameters for s in specs]))
            - sum(estimate_tokens(s.description) + 12 for s in specs)
        )
        messages = self._fit(transcript, room)
        if not WRITERS & {s.name for s in specs}:
            return messages, override
        spare = int((room - _size(messages)) * 0.8)  # la cuenta es aproximada: se deja margen
        reply = min(2 * profile.max_tokens, profile.num_ctx // 2, profile.reply_room + spare)
        return messages, override.model_copy(update={"max_tokens": max(profile.max_tokens, reply)})

    @staticmethod
    def _fit(transcript: list[Message], room: int) -> list[Message]:
        """Ajusta la conversación a la ventana del modelo: primero adelgaza lo antiguo, y solo si no basta descarta turnos."""
        messages = list(transcript)

        def total() -> int:
            return _size(messages)

        if total() <= room:
            return messages
        results = [i for i, m in enumerate(messages) if m.role == "tool"]
        for size in (1200, 300):
            for i in results[:-2]:
                if len(messages[i].content) > size:
                    old = messages[i]
                    messages[i] = Message("tool", clip(old.content, size), tool_call_id=old.tool_call_id, tool_name=old.tool_name)
                if total() <= room:
                    return messages
        latest = {str(c.arguments.get("path")): i for i, m in enumerate(messages) for c in m.tool_calls if c.name == "files_write"}
        long = [i for i, m in enumerate(messages[:-2]) if any(len(dumps(c.arguments)) > 800 for c in m.tool_calls)]
        # Antes las versiones de un archivo que ya se ha vuelto a escribir; después, de lo más antiguo a lo más reciente.
        for i in sorted(long, key=lambda i: all(latest.get(str(c.arguments.get("path")), i) <= i for c in messages[i].tool_calls)):
            slim = [ToolCall(c.name, _told(c.arguments), c.id) for c in messages[i].tool_calls]
            messages[i] = Message("assistant", messages[i].content, slim)
            if total() <= room:
                return messages
        head = 2 if len(messages) > 1 and messages[0].role == "system" else 1
        while total() > room and len(messages) > head + 3:
            del messages[head]
            while len(messages) > head + 1 and messages[head].role == "tool":
                del messages[head]
        if total() > room:
            longest = max(range(1, len(messages)), key=lambda i: len(messages[i].content), default=0)
            old = messages[longest]
            excess = int((total() - room) * 3.4) + 200
            messages[longest] = Message(
                old.role, clip(old.content, max(800, len(old.content) - excess)), old.tool_calls, old.tool_call_id, old.tool_name
            )
        return messages

    # ── Colaboración ─────────────────────────────────────────────────
    async def delegate(self, ctx: ToolContext, agent_id: str, task: str) -> str:
        """Otro agente hace el encargo dentro de la misma ejecución, con sus propias herramientas y permisos."""
        agent = self._agents.usable(agent_id)
        self.message(ctx.run_id, ctx.task_id, ctx.agent_id, agent_id, "assignment", task)
        tools = self.offered(agent, exclude=frozenset({"delegate", "mission_start"}))
        child = self.context(
            ctx.services,
            agent,
            tools,
            workspace=ctx.workspace,
            run_id=ctx.run_id,
            task_id=ctx.task_id,
            project_id=ctx.project_id,
            conversation_id=ctx.conversation_id,
            private=ctx.private,
            sources=ctx.sources,
            depth=ctx.depth + 1,
            on_wait=ctx.on_wait,
        )
        control = ctx.services.missions.control(ctx.run_id) or ctx.services.chat.control(ctx.run_id)
        if control is None:
            raise JarvisError("La ejecución ya no está activa")
        result = await self.run(
            agent,
            child,
            control,
            [
                Message("system", self.system_prompt(agent, tools)),
                Message(
                    "user",
                    f"Encargo de {ctx.agent_id}:\n{task}\n\nArchivos disponibles: {', '.join(ctx.workspace.listing(20)) or 'ninguno'}",
                ),
            ],
        )
        self.message(ctx.run_id, ctx.task_id, agent_id, ctx.agent_id, "result", result.text)
        failed = [c for c in result.calls if c["status"] != "ok"]
        note = f"\n\n[{agent['name']}: {len(result.calls)} usos de herramientas, {len(failed)} con error{', no llegó a terminar' if result.forced else ''}]"
        if child.unsourced():
            note += "\n[No ha consultado ninguna fuente: es conocimiento general del modelo, sin verificar. Díselo al usuario]"
        return result.text + note

    def message(self, run_id: str | None, task_id: str | None, sender: str, receiver: str, kind: str, content: str) -> None:
        if not run_id:
            return
        self._db.insert(
            "agent_messages",
            {
                "run_id": run_id,
                "task_id": task_id,
                "from_agent": sender,
                "to_agent": receiver,
                "kind": kind,
                "content": clip(content, 20_000),
                "created_at": now_iso(),
            },
        )
        self._bus.emit(
            "agent.message",
            persist=False,
            actor=sender,
            run_id=run_id,
            data={"from": sender, "to": receiver, "kind": kind, "preview": one_line(plain(content), 160)},
        )

    def step(self, ctx: ToolContext, type: str, title: str, content: dict[str, Any], duration_ms: int | None = None) -> None:
        if ctx.run_id:
            self.record(ctx.run_id, ctx.task_id, ctx.agent_id, type, title, content, duration_ms)

    def record(
        self,
        run_id: str,
        task_id: str | None,
        agent_id: str,
        type: str,
        title: str,
        content: dict[str, Any],
        duration_ms: int | None = None,
    ) -> None:
        """Una línea del diario de la ejecución: qué se pensó, qué se usó, qué se decidió."""
        content = redact_data(content)
        row = {
            "run_id": run_id,
            "task_id": task_id,
            "agent_id": agent_id,
            "type": type,
            "title": redact(title),
            "content": dumps(content),
            "duration_ms": duration_ms,
            "created_at": now_iso(),
        }
        step_id = self._db.insert("run_steps", row)
        self._bus.emit("run.step", persist=False, actor=agent_id, run_id=run_id, data={**row, "id": step_id, "content": content})
