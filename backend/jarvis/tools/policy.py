"""Motor de permisos. Decide si una acción se ejecuta, se consulta al usuario o se rechaza."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ..core.db import Database
from ..core.settings import SettingsStore
from .registry import LEVEL_NAMES, Tool, ToolContext

# Suelo que ningún ajuste puede rebajar: modificar y salir al exterior siempre pasan por una persona.
ALWAYS_ASK = {2, 4}


@dataclass(frozen=True)
class Decision:
    mode: Literal["auto", "ask", "deny"]
    reason: str


class Policy:
    def __init__(self, db: Database, settings: SettingsStore):
        self._db = db
        self._settings = settings

    def decide(self, tool: Tool, level: int, ctx: ToolContext, params: Any) -> Decision:
        if tool.name not in ctx.tools:
            return Decision("deny", f"El agente «{ctx.agent_id}» no tiene asignada la herramienta {tool.name}")
        if level > ctx.max_level:
            return Decision("deny", f"Requiere nivel {level} ({LEVEL_NAMES[level]}) y este agente llega al {ctx.max_level}")
        if tool.integration and not getattr(self._settings.integrations, tool.integration):
            return Decision("deny", f"La integración «{tool.integration}» está desactivada en Ajustes > Integraciones")

        permissions = self._settings.permissions
        mode = permissions.tools.get(tool.name) or permissions.levels[str(level)]  # type: ignore[index]
        if mode == "deny":
            return Decision("deny", f"Bloqueado por tus permisos ({LEVEL_NAMES[level].lower()})")
        if mode == "auto" and level in ALWAYS_ASK:
            mode = "ask"
        if mode == "auto":
            return Decision("auto", f"Nivel {level} permitido sin preguntar")
        if ctx.preauthorized and level < 4:
            return Decision("auto", "Autorizado por ti al activar la automatización")
        if self._granted(tool, ctx, params):
            return Decision("auto", "Autorizado por ti para esta misión")
        return Decision("ask", f"Nivel {level}: {LEVEL_NAMES[level].lower()}")

    def _granted(self, tool: Tool, ctx: ToolContext, params: Any) -> bool:
        if not ctx.run_id:
            return False
        target = tool.target(params) if tool.target else "*"
        return (
            self._db.one(
                "SELECT 1 AS yes FROM grants WHERE run_id = ? AND tool = ? AND target IN ('*', ?)",
                (ctx.run_id, tool.name, target),
            )
            is not None
        )
