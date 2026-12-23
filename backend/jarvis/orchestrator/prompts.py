"""Textos que usa el orquestador. Separados del motor para poder afinarlos sin tocar la lógica."""

from __future__ import annotations

from typing import Any

from ..core.util import clip

PLANNER = """Eres JARVIS y coordinas un equipo de agentes que trabaja en el ordenador del usuario. Divide el objetivo en tareas y asigna cada una al agente adecuado.

Equipo:
{team}

Reglas:
- El mínimo de tareas que resuelva bien el objetivo: entre 1 y 6. Si un solo agente puede con todo, una sola tarea.
- Cada tarea produce algo comprobable. Si es un archivo, di su nombre exacto (informe.md, analisis.md, app.py…).
- El agente no ve el objetivo original: escribe en «instructions» todo lo que necesita saber.
- «depends_on» lista los números de las tareas anteriores cuyo resultado hace falta.
- No crees tareas de revisión: el auditor comprueba cada resultado automáticamente.
- No pidas lo que el equipo no puede hacer con sus herramientas (por ejemplo, internet si nadie lo tiene).
- Escribe en español."""

AUDITOR = """Eres el auditor. Compruebas si un trabajo cumple lo que se pidió. Trabajas para quien hizo el encargo, no para quien lo ejecutó.

Decide con las pruebas que se te dan:
- Las comprobaciones automáticas son hechos: si alguna falla, no se aprueba.
- Aprueba si cumple lo pedido y no hay errores importantes. El estilo y las mejoras opcionales no son motivo de rechazo.
- Rechaza si falta algo que se pidió, si hay afirmaciones o cifras sin respaldo, contradicciones o partes sin terminar.
- En «issues» describe cada problema con su sitio exacto. En «corrections», qué debe cambiar, en órdenes concretas.
Escribe en español."""

RECOVERY = """Eres JARVIS, coordinador del equipo. Una tarea ha fallado varias veces. Decide cómo seguir:
- retry: el mismo agente puede lograrlo con un encargo mejor explicado o más sencillo.
- reassign: otro agente está mejor preparado.
- skip: el objetivo se puede cumplir razonablemente sin esta tarea.
- abort: sin esta tarea no tiene sentido continuar.
Agentes: {agents}."""

SYNTHESIS = """Eres JARVIS. Tu equipo ha terminado y ahora presentas el resultado al usuario.

- Empieza por la conclusión o el resultado principal, sin preámbulos.
- Usa solo lo que aparece en los resultados del equipo. No añadas cifras ni hechos nuevos. Conserva las citas [n].
- Indica qué archivos se han creado y para qué sirve cada uno.
- Si algo no se ha conseguido o hay reservas, dilo con claridad al final.
- Markdown sobrio: títulos solo si ayudan."""


def team(agents: list[dict[str, Any]], offered: dict[str, list[str]]) -> str:
    return "\n".join(
        f"- {a['id']}: {a['role']}. {a['description']} Herramientas: {', '.join(offered[a['id']]) or 'ninguna'}." for a in agents
    )


def objective(goal: str, criteria: list[str]) -> str:
    return f"OBJETIVO DE LA MISIÓN\n{goal}" + ("\n\nCRITERIOS DE ÉXITO\n" + "\n".join(f"- {c}" for c in criteria) if criteria else "")


def assignment(
    goal: str, criteria: list[str], task: dict[str, Any], position: tuple[int, int], inputs: list[dict[str, Any]], files: list[str]
) -> str:
    """Todo lo que un agente necesita para trabajar solo."""
    parts = [objective(goal, criteria)] if position[1] > 1 else []
    parts.append(f"TU ENCARGO{f' ({position[0]} de {position[1]})' if position[1] > 1 else ''}: {task['title']}\n{task['instructions']}")
    if task["deliverable"]:
        parts.append(f"RESULTADO ESPERADO\n{task['deliverable']}")
    if inputs:
        share = max(900, 7000 // len(inputs))
        parts.append(
            "RESULTADOS DE TAREAS ANTERIORES\n"
            + "\n\n".join(
                f"## {i['title']} ({i['agent_id']}, {'terminada' if i['status'] == 'completed' else 'NO SE COMPLETÓ'})\n"
                f"{clip(i['output'] or 'Sin resultado', share)}"
                for i in inputs
            )
        )
    parts.append(f"ARCHIVOS DISPONIBLES: {', '.join(files) if files else 'ninguno todavía'}")
    parts.append("Cuando termines, responde con el resultado y el nombre exacto de los archivos que hayas creado.")
    return "\n\n".join(parts)


def evidence(checks: list[dict[str, Any]]) -> str:
    return (
        "\n".join(f"- [{'OK' if c['ok'] else 'FALLO'}] {c['name']}{': ' + c['detail'] if c['detail'] else ''}" for c in checks)
        or "- Ninguna aplicable"
    )
