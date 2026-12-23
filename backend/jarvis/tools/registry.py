"""Definición y catálogo de herramientas.

Una herramienta es una función asíncrona con parámetros validados y un nivel de permiso:
  0 consultar · 1 crear dentro del espacio de trabajo · 2 modificar · 3 ejecutar procesos · 4 acciones externas
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from ..core.errors import NotFound
from ..llm.base import ToolSpec, inline_schema

if TYPE_CHECKING:
    from ..core.services import Services
    from .workspace import Workspace

LEVEL_NAMES = {
    0: "Consultar",
    1: "Crear en el espacio de trabajo",
    2: "Modificar con autorización",
    3: "Ejecutar procesos controlados",
    4: "Acción externa",
}


MADE_UP = "OJO, DATOS SIMULADOS: este programa los genera al azar. No son medidas ni datos del usuario. Si los usas, di que son simulados."

_CODE = re.compile(r"(```.*?(?:```|$)|`[^`\n]*`)", re.S)
_CITE = re.compile(r"(?:[ \t]+|(?<![\w\])]))\[(n|\d{1,2}(?:\s*,\s*\d{1,2})*)\](?!\()")
_LISTED = re.compile(r"(?:^[ \t]*(?:[-*][ \t]+)?\[\d{1,2}\](?!\()[^\n]*(?:\n+|\Z)){2,}\Z", re.M)
_LIST_TITLE = re.compile(
    r"(?:\n+-{3,}[ \t]*)?\n+(?:#{1,6}[ \t]+|\*\*)(?:\d+[.)]?[ \t]+)?(?:referencias|fuentes|bibliograf[ií]a|citas|notas)\b[^\n]*\s*\Z", re.I
)


def without_phantoms(text: str, known: set[int]) -> str:
    """Quita las citas a fuentes que no existen y, si cierra el texto, su lista: un modelo pequeño a veces las numera por costumbre."""

    def keep(match: re.Match[str]) -> str:  # «[n]» es como se le explica que cite: también lo copia
        return match[0] if match[1] != "n" and known.issuperset(int(n) for n in match[1].split(",")) else ""

    def real(match: re.Match[str]) -> str:
        return "".join(line for line in match[0].splitlines(keepends=True) if (n := re.search(r"\[(\d+)\]", line)) and int(n[1]) in known)

    listed = _LISTED.sub(real, text)
    if listed != text:
        text = _LIST_TITLE.sub("", listed.rstrip()) if not known else listed.rstrip()
    return "".join(part if i % 2 else _CITE.sub(keep, part) for i, part in enumerate(_CODE.split(text)))


class SourceRegistry:
    """Numera las fuentes consultadas en un turno para poder citarlas como [1], [2]…"""

    def __init__(self, items: list[dict[str, Any]] | None = None):
        self.items: list[dict[str, Any]] = items or []

    def clean(self, text: str) -> str:
        return without_phantoms(text, {item["n"] for item in self.items})

    def add(self, kind: str, ref: str, title: str, snippet: str, **extra: Any) -> int:
        for item in self.items:
            if item["kind"] == kind and item["ref"] == ref:
                return item["n"]
        number = len(self.items) + 1
        self.items.append({"n": number, "kind": kind, "ref": ref, "title": title, "snippet": snippet[:600], **extra})
        return number


@dataclass
class ToolContext:
    services: Services
    agent_id: str
    workspace: Workspace
    run_id: str | None = None
    task_id: str | None = None
    project_id: str | None = None
    conversation_id: str | None = None
    automation_run_id: str | None = None
    tools: frozenset[str] = frozenset()
    max_level: int = 1
    private: bool = False
    sources: SourceRegistry = field(default_factory=SourceRegistry)
    depth: int = 0
    # Nodo de automatización cuya acción exacta ya autorizó el usuario al activarla.
    preauthorized: bool = False
    on_wait: Callable[[bool], None] | None = None

    def unsourced(self) -> bool:
        return unsourced(self.services, self.agent_id, self.run_id, self.sources, self.task_id)


NO_SOURCES = "**Sin fuentes consultadas.**"


def unsourced(services: Services, agent_id: str, run_id: str | None, sources: SourceRegistry, task_id: str | None = None) -> bool:
    """Su oficio es buscar en fuentes y aquí no ha consultado ninguna: lo que escriba es lo que el modelo cree saber."""
    if sources.items or not run_id or "web_search" not in services.agents.get(agent_id)["tools"]:
        return False
    if task_id and services.db.value("SELECT depends_on FROM run_tasks WHERE id = ?", (task_id,)) not in (None, "[]"):
        return False  # trabaja con lo que le han pasado otros
    # Leer lo que ha escrito él, u otro del equipo, no es consultar una fuente.
    read = """SELECT 1 FROM tool_calls c WHERE c.run_id = ? AND c.agent_id = ? AND (? IS NULL OR c.task_id = ?)
      AND c.tool = 'files_read' AND c.status = 'ok'
      AND NOT EXISTS (SELECT 1 FROM artifacts a WHERE a.run_id = c.run_id AND a.created_at <= c.created_at
                      AND a.path LIKE '%/' || json_extract(c.args, '$.path'))"""
    return services.db.one(read, (run_id, agent_id, task_id, task_id)) is None


@dataclass
class ToolResult:
    text: str
    data: Any = None


Handler = Callable[[ToolContext, Any], Awaitable[ToolResult]]


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    level: int
    params: type[BaseModel]
    handler: Handler
    category: str
    timeout_s: float = 60
    integration: str | None = None
    dynamic_level: Callable[[ToolContext, Any], int] | None = None
    preview: Callable[[ToolContext, Any], dict[str, Any]] | None = None
    target: Callable[[Any], str] | None = None
    scopes: tuple[str, ...] = ("once",)
    max_chars: int = 6000

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, inline_schema(self.params.model_json_schema()))

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "level": self.level,
            "level_name": LEVEL_NAMES[self.level],
            "category": self.category,
            "integration": self.integration,
            "variable_level": self.dynamic_level is not None,
            "timeout_s": self.timeout_s,
            "parameters": inline_schema(self.params.model_json_schema()),
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def add(self, *tools: Tool) -> None:
        for tool in tools:
            if tool.name in self._tools:
                raise ValueError(f"Herramienta duplicada: {tool.name}")
            self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError:
            raise NotFound(f"No existe la herramienta «{name}»", code="unknown_tool") from None

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def all(self) -> list[Tool]:
        return sorted(self._tools.values(), key=lambda t: (t.category, t.level, t.name))

    def specs(self, names: list[str]) -> list[ToolSpec]:
        return [self._tools[n].spec() for n in names if n in self._tools]
