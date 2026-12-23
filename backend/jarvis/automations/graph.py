"""Forma de un flujo: tipos de nodo, validación, plantillas {{…}} y condiciones. Aquí nada se ejecuta."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime
from typing import Any, Literal

from cronsim import CronSim, CronSimError
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..core.errors import Invalid, explain
from ..core.util import MONTHS, WEEKDAYS, human_moment, human_time, local_now, local_tz, strip_accents
from ..projects.schedule import topological
from ..projects.service import Priority

# Sucesos que pueden disparar un flujo. Lista cerrada: lo interno del motor no se expone.
EVENTS: dict[str, str] = {
    "document.indexed": "Un documento está listo",
    "document.failed": "Un documento no se pudo leer",
    "run.completed": "Un agente o misión termina",
    "run.failed": "Un agente o misión falla",
    "run.paused": "Una misión queda en pausa",
    "task.completed": "Una tarea se completa",
    "task.unblocked": "Una tarea queda desbloqueada",
    "project.created": "Se crea un proyecto",
    "project.completed": "Un proyecto se completa",
    "approval.requested": "Se pide una autorización",
    "memory.conflict": "Aparece una contradicción en la memoria",
    "tool.failed": "Una herramienta falla",
    "automation.failed": "Otra automatización falla",
    "chat.failed": "Una respuesta del chat falla",
}


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Manual(Config):
    pass


class Schedule(Config):
    cron: str = Field("0 9 * * *", max_length=100)

    @field_validator("cron")
    @classmethod
    def _valid(cls, value: str) -> str:
        try:
            CronSim(value, datetime(2026, 1, 1))
        except CronSimError:
            raise ValueError("Horario no válido: usa el formato «minuto hora día mes día-semana»") from None
        return value


def clock(value: str) -> datetime:
    """Una cita escrita en la hora del reloj del usuario: «2026-12-24T09:00»."""
    try:
        if len(value) < 16:  # un día sin hora no es una cita
            raise ValueError
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Escribe el día y la hora") from None
    return (moment if moment.tzinfo else moment.replace(tzinfo=local_tz())).astimezone(local_tz()).replace(second=0, microsecond=0)


class Once(Config):
    at: str = Field(min_length=1, max_length=40)

    @field_validator("at")
    @classmethod
    def _valid(cls, value: str) -> str:
        return f"{clock(value):%Y-%m-%dT%H:%M}"


class Filter(Config):
    field: str = Field(max_length=80)
    op: Literal["equals", "not_equals", "contains", "not_contains", "gt", "lt", "exists", "matches"] = "equals"
    value: str = Field("", max_length=400)


class OnEvent(Config):
    event: str
    filters: list[Filter] = Field(default_factory=list, max_length=8)

    @field_validator("event")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in EVENTS:
            raise ValueError("Ese suceso no puede disparar flujos")
        return value


class OnDocument(Config):
    folder: str = Field("", description="Solo documentos de esta carpeta (y sus subcarpetas)", max_length=240)
    inbox_only: bool = False


class Condition(Config):
    left: str = Field(max_length=400)
    op: Literal["equals", "not_equals", "contains", "not_contains", "gt", "lt", "exists", "matches"] = "contains"
    right: str = Field("", max_length=400)


class Delay(Config):
    seconds: int = Field(60, ge=1, le=86_400)


class Approval(Config):
    message: str = Field(min_length=3, max_length=600)


class Action(Config):
    retries: int = Field(0, ge=0, le=5)
    retry_delay_s: int = Field(20, ge=1, le=3600)
    on_error: Literal["stop", "continue"] = "stop"


class Agent(Action):
    agent_id: str = Field(min_length=1)
    task: str = Field(min_length=5, max_length=6000)
    project_id: str = ""
    audit: bool = True


class Mission(Action):
    goal: str = Field(min_length=5, max_length=6000)
    project_id: str = ""
    review_plan: bool = False


class Ask(Action):
    prompt: str = Field(min_length=3, max_length=12_000)


class ToolCall(Action):
    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    project_id: str = ""


class Notify(Action):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=1200)
    level: Literal["info", "success", "warning", "error"] = "info"
    desktop: bool = False  # además, como notificación de macOS aunque los avisos del sistema estén apagados


class NewTask(Action):
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=4000)
    priority: Priority = "medium"
    agent_id: str = ""
    due_in_days: int | None = Field(None, ge=0, le=730)


class Report(Action):
    project_id: str = Field(min_length=1)


NODES: dict[str, type[Config]] = {
    "trigger.manual": Manual,
    "trigger.once": Once,
    "trigger.schedule": Schedule,
    "trigger.event": OnEvent,
    "trigger.document": OnDocument,
    "logic.condition": Condition,
    "logic.delay": Delay,
    "logic.approval": Approval,
    "action.agent": Agent,
    "action.mission": Mission,
    "action.ask": Ask,
    "action.tool": ToolCall,
    "action.notify": Notify,
    "action.task": NewTask,
    "action.report": Report,
}
NAMES = {
    "trigger.manual": "Inicio manual",
    "trigger.once": "Fecha concreta",
    "trigger.schedule": "Horario",
    "trigger.event": "Suceso",
    "trigger.document": "Documento añadido",
    "logic.condition": "Condición",
    "logic.delay": "Espera",
    "logic.approval": "Tu visto bueno",
    "action.agent": "Encargo a un agente",
    "action.mission": "Misión",
    "action.ask": "Preguntar al modelo",
    "action.tool": "Herramienta",
    "action.notify": "Aviso",
    "action.task": "Crear tarea",
    "action.report": "Informe de proyecto",
}
BRANCHES = {"logic.condition": ("true", "false"), "logic.approval": ("approved", "denied")}


class Node(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    type: str
    label: str = Field("", max_length=80)
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    config: dict[str, Any] = Field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.label or NAMES.get(self.type, self.type)


class Edge(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = ""
    source: str
    target: str
    branch: str = ""


class Graph(BaseModel):
    model_config = ConfigDict(extra="ignore")
    nodes: list[Node] = Field(default_factory=list, max_length=60)
    edges: list[Edge] = Field(default_factory=list, max_length=150)

    def node(self, node_id: str) -> Node:
        return next(n for n in self.nodes if n.id == node_id)

    def triggers(self) -> list[Node]:
        return [n for n in self.nodes if n.type.startswith("trigger.")]

    def only_notifies(self) -> bool:
        """Un flujo que solo avisa: llegar tarde no hace daño, y no llegar sí."""
        return all(n.type.startswith("trigger.") or n.type == "action.notify" for n in self.nodes)

    def incoming(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id]

    def reachable(self, start: str) -> set[str]:
        found, queue = {start}, [start]
        while queue:
            current = queue.pop()
            for edge in self.edges:
                if edge.source == current and edge.target not in found:
                    found.add(edge.target)
                    queue.append(edge.target)
        return found

    def order(self) -> list[Node]:
        depends = {n.id: [e.source for e in self.incoming(n.id)] for n in self.nodes}
        return [self.node(i) for i in topological([n.id for n in self.nodes], depends)]


def parse_config(node: Node) -> Config:
    return NODES[node.type].model_validate(node.config)


def problems(graph: Graph, *, agents: set[str], tools: Any, projects: set[str]) -> list[dict[str, str]]:
    """Todo lo que impediría ejecutar el flujo, señalando el nodo. Lista vacía = se puede activar."""
    found: list[dict[str, str]] = []

    def report(node_id: str, message: str) -> None:
        found.append({"node": node_id, "message": message})

    ids = [n.id for n in graph.nodes]
    if len(ids) != len(set(ids)):
        return [{"node": "", "message": "Hay nodos con el mismo identificador"}]
    if not graph.triggers():
        report("", "Falta un disparador: ¿cuándo debe empezar?")
    if not any(n.type.startswith("action.") for n in graph.nodes):
        report("", "Falta al menos una acción")
    for edge in graph.edges:
        if edge.source not in ids or edge.target not in ids:
            return [*found, {"node": "", "message": "Hay una conexión que apunta a un nodo inexistente"}]
        source, target = graph.node(edge.source), graph.node(edge.target)
        if target.type.startswith("trigger."):
            report(target.id, "Un disparador no puede tener entradas")
        allowed = ("", "error") if source.type.startswith("action.") else BRANCHES.get(source.type, ("",))
        if edge.branch not in allowed:
            report(source.id, f"Conecta la salida con una de sus ramas: {', '.join(b or 'normal' for b in allowed)}")
    try:
        graph.order()
    except ValueError:
        return [*found, {"node": "", "message": "El flujo tiene un bucle: un nodo acabaría esperándose a sí mismo"}]
    live = set().union(*(graph.reachable(t.id) for t in graph.triggers())) if graph.triggers() else set()
    for node in graph.nodes:
        if node.type not in NODES:
            report(node.id, "Tipo de nodo desconocido")
            continue
        if live and node.id not in live:
            report(node.id, "No está conectado a ningún disparador")
        try:
            config = parse_config(node)
        except ValidationError as error:
            first = error.errors()[0]
            field = ".".join(map(str, first["loc"]))
            missing = first["type"] in ("missing", "string_too_short")
            report(node.id, f"Rellena «{FIELD_NAMES.get(field, field)}»" if missing else explain([first], FIELD_NAMES)[0]["message"])
            continue
        for key in ("agent_id",):
            value = getattr(config, key, "")
            if value and value not in agents:
                report(node.id, "Ese agente no existe o está desactivado")
        project = getattr(config, "project_id", "")
        if project and "{{" not in project and project not in projects:
            report(node.id, "Ese proyecto ya no existe")
        if isinstance(config, ToolCall):
            if config.tool not in tools:
                report(node.id, "Esa herramienta no existe")
            elif not has_template(config.args):
                try:
                    tools.get(config.tool).params.model_validate(config.args)
                except ValidationError as error:
                    report(node.id, f"Parámetro de la herramienta: {explain(error.errors())[0]['message']}")
        upstream = _ancestors(graph, node.id)
        for reference in sorted(set(_references(node.config))):
            root, _, rest = reference.partition(".")
            if root not in ("trigger", "nodes", "now"):
                report(node.id, f"No existe la variable {{{{{reference}}}}}: usa trigger, nodes o now")
            elif root == "nodes" and rest.split(".")[0] not in upstream:
                report(node.id, f"«{rest.split('.')[0]}» no se ejecuta antes que este nodo")
    return found


FIELD_NAMES = {
    "agent_id": "agente",
    "task": "encargo",
    "goal": "objetivo",
    "title": "título",
    "project_id": "proyecto",
    "tool": "herramienta",
    "prompt": "pregunta",
    "message": "mensaje",
    "left": "valor que se compara",
    "event": "suceso",
    "cron": "horario",
    "at": "día y hora",
}


def _ancestors(graph: Graph, node_id: str) -> set[str]:
    found: set[str] = set()
    queue = [node_id]
    while queue:
        for edge in graph.incoming(queue.pop()):
            if edge.source not in found:
                found.add(edge.source)
                queue.append(edge.source)
    return found


# ── Plantillas ───────────────────────────────────────────────────────
_SLOT = re.compile(r"\{\{\s*([\w.-]+)\s*\}\}")


def _references(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield from _SLOT.findall(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _references(item)
    elif isinstance(value, list):
        for item in value:
            yield from _references(item)


def has_template(value: Any) -> bool:
    return any(True for _ in _references(value))


def lookup(path: str, scope: dict[str, Any]) -> Any:
    """Recorre «trigger.document.title». Solo lee datos: no evalúa expresiones ni accede a atributos."""
    value: Any = scope
    for part in path.split("."):
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit():
            value = value[int(part)] if int(part) < len(value) else None
        else:
            return None
    return value


def render(value: Any, scope: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {k: render(v, scope) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, scope) for v in value]
    if not isinstance(value, str):
        return value
    if whole := _SLOT.fullmatch(value.strip()):
        found = lookup(whole.group(1), scope)
        return "" if found is None else found

    def fill(match: re.Match[str]) -> str:
        found = lookup(match.group(1), scope)
        if isinstance(found, (dict, list)):
            from ..core.util import dumps

            return dumps(found)
        return "" if found is None else str(found)

    return _SLOT.sub(fill, value)


# ── Condiciones ──────────────────────────────────────────────────────
def _plain(value: Any) -> str:
    return strip_accents(str(value if value is not None else "")).strip().lower()


def _number(value: Any) -> float:
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        raise Invalid(f"«{value}» no es un número") from None


def _wildcard(pattern: str, text: str) -> bool:
    """Comodines * y ?, sin expresiones regulares: con un texto preparado para ello, esas pueden no terminar nunca."""
    p = t = 0
    star, mark = -1, 0
    while t < len(text):
        if p < len(pattern) and pattern[p] == "*":
            star, mark, p = p, t, p + 1
        elif p < len(pattern) and pattern[p] in ("?", text[t]):
            p, t = p + 1, t + 1
        elif star >= 0:  # el último * se come una letra más
            mark += 1
            p, t = star + 1, mark
        else:
            return False
    return set(pattern[p:]) <= {"*"}


def compare(left: Any, op: str, right: Any) -> bool:
    match op:
        case "exists":
            return left not in (None, "", [], {})
        case "equals":
            return _plain(left) == _plain(right)
        case "not_equals":
            return _plain(left) != _plain(right)
        case "contains":
            return _plain(right) in _plain(left)
        case "not_contains":
            return _plain(right) not in _plain(left)
        case "gt":
            return _number(left) > _number(right)
        case "lt":
            return _number(left) < _number(right)
        case "matches":
            return _wildcard(_plain(right), _plain(left)[:2000])
    raise Invalid(f"Comparación desconocida: {op}")


def next_time(cron: str, after: datetime | None = None) -> datetime:
    return next(CronSim(cron, after or local_now()))


def describe(node: Node) -> str:
    """Cuándo salta un disparador de hora, con palabras: «jueves 24 de diciembre a las 9:00», «cada lunes a las 9:00»."""
    if node.type == "trigger.once":
        moment = clock(node.config["at"])
        near = {0: "hoy, ", 1: "mañana, "}.get((moment.date() - local_now().date()).days, "")
        return near + human_moment(moment)
    cron = node.config["cron"]
    minute, hour, day, month, weekday = cron.split()
    first, *more = (
        [human_time(int(h), int(minute)) for h in hour.split(",")] if minute.isdigit() and re.fullmatch(r"[\d,]+", hour) else [""]
    )
    at = " y ".join([", ".join([first, *(h.split()[-1] for h in more[:-1])]), more[-1].split()[-1]]) if more else first
    if minute.isdigit() and (hour, day, month, weekday) == ("*", "*", "*", "*"):
        return "cada hora" + (f", en el minuto {int(minute)}" if int(minute) else " en punto")
    match (day.isdigit(), month.isdigit(), weekday):
        case _ if not at:
            return f"con el horario «{cron}»"
        case (False, False, "*") if day == month == "*":
            return f"cada día {at}"
        case (False, False, "1-5") if day == month == "*":
            return f"de lunes a viernes {at}"
        case (False, False, _) if day == month == "*" and weekday.isdigit():
            return f"cada {WEEKDAYS[int(weekday) - 1]} {at}"  # en cron, 0 y 7 son domingo
        case (True, False, "*") if month == "*":
            return f"el día {day} de cada mes {at}"
        case (True, True, "*"):
            return f"cada {day} de {MONTHS[int(month) - 1]} {at}"
    return f"con el horario «{cron}»"
