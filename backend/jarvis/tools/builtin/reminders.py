"""Recordatorios: una cita y un aviso. Cada uno es una automatización de dos bloques, a la vista en Automation."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from ...automations.engine import AutomationIn
from ...automations.graph import Graph, Node, describe, next_time
from ...core.errors import Invalid, NotFound
from ...core.util import human_moment, local_now, one_line, strip_accents
from ...core.when import Said, reminder_text, trigger, understand
from ..registry import Tool, ToolContext, ToolResult

Rows = list[tuple[dict[str, Any], Node]]


class ReminderCreateArgs(BaseModel):
    text: str = Field(description="Qué recordar, sin el día ni la hora, por ejemplo «Llamar al gestor»", min_length=2, max_length=160)
    date: str = Field("", description="Día AAAA-MM-DD. Si se repite, el primero")
    time: str = Field("", description="Hora HH:MM, de 00:00 a 23:59")
    in_minutes: int | None = Field(None, description="Solo si dice «dentro de…»: minutos que faltan", ge=1, le=525_600)
    repeat: Literal["no", "daily", "weekdays", "weekly", "monthly", "yearly"] = Field(
        "no", description="daily: cada día; weekdays: de lunes a viernes; weekly: cada semana; monthly: cada mes; yearly: cada año"
    )
    every_hours: Literal[1, 2, 3, 4, 6, 8, 12] | None = Field(None, description="Solo si dice «cada N horas»")


class ReminderCancelArgs(BaseModel):
    reminder: str = Field(description="Identificador del recordatorio, o parte de su texto", min_length=2)


class Nothing(BaseModel):
    pass


def _heard(ctx: ToolContext) -> Said | None:
    """Lo que has pedido con tus palabras. Manda sobre lo que el modelo haya entendido."""
    if not ctx.conversation_id:
        return None
    rows = ctx.services.db.all(
        "SELECT role, content FROM messages WHERE conversation_id = ? AND role IN ('user', 'assistant') AND content <> '' ORDER BY seq DESC LIMIT 3",
        (ctx.conversation_id,),
    )
    request = reminder_text([(r["role"], r["content"]) for r in reversed(rows)])
    return understand(request, local_now()) if request else None


def _agreed(ctx: ToolContext, args: ReminderCreateArgs) -> Said:
    """Cuándo. Si tu frase lo dice claro, manda la frase: un modelo pequeño se equivoca al copiar una de cada cuatro."""
    clock_time = re.sub(r"^(\d)(?=[:.h])", r"0\1", args.time.strip()).replace(".", ":").replace("h", ":")
    asked = Said(args.date.strip(), clock_time, args.in_minutes or 0, args.repeat, args.every_hours or 0)
    if heard := _heard(ctx):
        if heard.problem:
            raise Invalid(heard.problem)
        if not heard.complete:
            raise Invalid("El usuario no ha dicho la hora: pregúntasela")
        if not heard.agrees(asked):
            return heard
    return asked


def _pending(ctx: ToolContext) -> Rows:
    """Las automatizaciones activas que son solo una cita y un aviso, las más próximas primero."""
    found: Rows = []
    for automation in ctx.services.automations.list():
        graph = Graph.model_validate(automation["graph"])
        triggers = graph.triggers()
        if (
            automation["enabled"]
            and graph.only_notifies()
            and len(triggers) == 1
            and triggers[0].type in ("trigger.once", "trigger.schedule")
        ):
            found.append((automation, triggers[0]))
    return sorted(found, key=lambda item: item[0]["next_run_at"] or "9")


def _find(ctx: ToolContext, wanted: str) -> tuple[dict[str, Any], Node]:
    pending = _pending(ctx)
    key = strip_accents(wanted).lower().strip(" «».")
    names = {a["id"]: strip_accents(a["name"]).lower() for a, _ in pending}
    # A menudo copia la línea entera, con la fecha: también vale.
    found = [r for r in pending if r[0]["id"] in wanted] or [r for r in pending if key in names[r[0]["id"]] or names[r[0]["id"]] in key]
    if len(found) == 1:
        return found[0]
    if found:
        raise Invalid("Hay varios así, indica el id: " + "; ".join(f"{a['name']} (id={a['id']})" for a, _ in found))
    raise NotFound("No hay ningún recordatorio así. Pendientes: " + ("; ".join(a["name"] for a, _ in pending) or "ninguno"))


async def reminder_create(ctx: ToolContext, args: ReminderCreateArgs) -> ToolResult:
    text = one_line(re.sub(r"[{}]", "", args.text), 160).strip(" .«»")
    if len(text) < 2:
        raise Invalid("Falta qué hay que recordar")
    text = text[0].upper() + text[1:]
    kind, config = trigger(_agreed(ctx, args), local_now())
    start = {"id": "n1", "type": kind, "config": config}
    said = describe(Node.model_validate(start))
    for automation, node in _pending(ctx):
        if automation["name"] == text and node.config == config:
            return ToolResult(f"Ya estaba creado: «{text}», {said}", {"automation_id": automation["id"]})
    notice = {"title": text, "body": "Previsto para el {{trigger.when}}", "level": "info", "desktop": True}
    graph = Graph.model_validate(
        {
            "nodes": [
                {**start, "position": {"x": 80, "y": 200}},
                {"id": "n2", "type": "action.notify", "config": notice, "position": {"x": 430, "y": 200}},
            ],
            "edges": [{"id": "e1", "source": "n1", "target": "n2"}],
        }
    )
    engine = ctx.services.automations
    created = engine.create(AutomationIn(name=text[:120], description="Recordatorio", graph=graph), ctx.agent_id)
    engine.enable(created["id"], actor=ctx.agent_id)
    if kind == "trigger.schedule":
        said += f". El próximo, {human_moment(next_time(config['cron']))}"
    return ToolResult(
        f"Recordatorio creado: «{text}», {said}. Llegará como aviso si JARVIS está abierto; si no, en cuanto se abra. (id={created['id']})",
        {"automation_id": created["id"]},
    )


async def reminders_list(ctx: ToolContext, args: Nothing) -> ToolResult:
    lines = []
    for automation, node in _pending(ctx):
        again = f"; el próximo, {human_moment(next_time(node.config['cron']))}" if node.type == "trigger.schedule" else ""
        lines.append(f"- {automation['name']}: {describe(node)}{again} (id={automation['id']})")
    return ToolResult("\n".join(lines) or "No hay ningún recordatorio pendiente", {"count": len(lines)})


def _cancel_preview(ctx: ToolContext, args: ReminderCancelArgs) -> dict[str, Any]:
    automation, node = _find(ctx, args.reminder)
    return {"title": "Quitar un recordatorio", "content": f"{automation['name']}: {describe(node)}"}


async def reminder_cancel(ctx: ToolContext, args: ReminderCancelArgs) -> ToolResult:
    automation, _ = _find(ctx, args.reminder)
    ctx.services.automations.delete(automation["id"], actor=ctx.agent_id)
    return ToolResult(f"Recordatorio quitado: {automation['name']}")


TOOLS = [
    Tool(
        "reminder_create",
        "Crear recordatorio",
        "Programa un aviso para el usuario en un día y una hora, una vez o repetido.",
        1,
        ReminderCreateArgs,
        reminder_create,
        "recordatorios",
    ),
    Tool(
        "reminders_list",
        "Ver recordatorios",
        "Recordatorios y avisos pendientes, con su día y su hora.",
        0,
        Nothing,
        reminders_list,
        "recordatorios",
    ),
    Tool(
        "reminder_cancel",
        "Quitar recordatorio",
        "Elimina un recordatorio pendiente.",
        2,
        ReminderCancelArgs,
        reminder_cancel,
        "recordatorios",
        preview=_cancel_preview,
    ),
]
