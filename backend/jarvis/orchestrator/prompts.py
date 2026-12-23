"""Textos que usa el orquestador. Separados del motor para poder afinarlos sin tocar la lógica."""

from __future__ import annotations

import re
from typing import Any

from ..core.util import clip
from ..tools.sandbox import KIT

PLANNER = """Eres JARVIS y coordinas un equipo de agentes que trabaja en el ordenador del usuario. Divide el objetivo en tareas y asigna cada una al agente adecuado.

Equipo:
{team}

Reglas:
- El mínimo de tareas que resuelva bien el objetivo: entre 1 y 6. Si un solo agente puede con todo, una sola tarea.
- Solo lo que el objetivo pide. No añadas estrategias, riesgos, estadísticas ni planes que nadie ha pedido.
- Cada tarea produce algo comprobable. Si es un archivo, di su nombre exacto (informe.md, analisis.md, app.py…).
- El agente no ve el objetivo original: escribe en «instructions» todo lo que necesita saber.
- «depends_on» lista los números de todas las tareas anteriores cuyo resultado hace falta. La tarea final reúne las demás.
- Un informe lo redacta quien trabaja el contenido: investigador, analista o estratega. El programador, solo para código.
- No crees tareas de revisión: el auditor comprueba cada resultado automáticamente.
- Quien programa también prueba lo que hace: no crees otra tarea para probar un programa ni para medir su rendimiento.
- El analista trabaja con datos que ya existen. Si nadie los tiene, no le des tarea: se los inventaría.
- No pidas lo que el equipo no puede hacer con sus herramientas (por ejemplo, internet si nadie lo tiene).
- Escribe en español."""

AUDITOR = """Eres el auditor. Compruebas si un trabajo cumple lo que se pidió. Trabajas para quien hizo el encargo, no para quien lo ejecutó.

Por este orden:
1. «points»: una entrada por cada cosa que se pidió. Qué era, qué hay en el resultado sobre eso (copia la cifra o la frase) y si se cumple. Compara cada cifra con la de las herramientas y rehaz las cuentas.
2. «issues»: solo los problemas importantes, con su sitio exacto. Son problemas lo que falta, las cifras o afirmaciones sin respaldo, las contradicciones y las partes sin terminar.
3. «corrections»: qué debe cambiar, en órdenes concretas.
4. «approved»: true si se cumple todo lo pedido. El estilo, el formato y las mejoras opcionales no son motivo de rechazo.
Las comprobaciones automáticas son hechos: si alguna falla, no se aprueba. Si no hay problemas, deja «issues» y «corrections» vacíos.
Escribe en español."""

BARE = """- Fuentes consultadas: ninguna, porque no hay ninguna a su alcance. El programa ya lo avisa en el documento y en la entrega.
  No pidas fuentes, citas, contradicciones entre fuentes ni cifras más concretas: tendría que inventárselas.
  Comprueba que esté lo demás que se pidió, que no se contradiga y que las cuentas salgan.
"""

OFFLINE = f"""- Bibliotecas a su alcance: {KIT}. No se puede instalar ninguna otra.
  No pidas usar ni instalar otra, aunque la investigación la recomiende: un prototipo enseña la idea con lo que hay.
"""

FINAL_AUDIT = """

Esta es la auditoría final: compara la respuesta con el objetivo y con los resultados del equipo.
El trabajo ya está cerrado y solo se puede cambiar el texto de la respuesta. En «corrections» pide solo cambios en ese texto:
lo que sobra, lo que falta contar y lo que no coincide con los resultados. No pidas cambiar ni crear archivos."""

RECOVERY = """Eres JARVIS, coordinador del equipo. Una tarea ha fallado varias veces. Decide cómo seguir:
- retry: el mismo agente puede lograrlo con un encargo mejor explicado o más sencillo.
- reassign: otro agente está mejor preparado.
- skip: el objetivo se puede cumplir razonablemente sin esta tarea.
- abort: sin esta tarea no tiene sentido continuar.
Agentes: {agents}."""

SYNTHESIS = """Eres JARVIS. Tu equipo ha terminado y ahora presentas el resultado al usuario.

- Empieza por la conclusión o el resultado principal, sin preámbulos.
- Usa solo lo que aparece en los resultados del equipo. No añadas cifras ni hechos nuevos.
- Indica qué archivos se han creado y para qué sirve cada uno.
- Si algo no se ha conseguido o hay reservas, dilo con claridad al final. No digas que un archivo existe si no está en ARCHIVOS CREADOS.
- Markdown sobrio: títulos solo si ayudan."""


def team(agents: list[dict[str, Any]], offered: dict[str, list[str]]) -> str:
    return "\n".join(
        f"- {a['id']}: {a['role']}. {a['description']} Herramientas: {', '.join(offered[a['id']]) or 'ninguna'}." for a in agents
    )


def objective(goal: str, criteria: list[str]) -> str:
    return f"OBJETIVO DE LA MISIÓN\n{goal}" + ("\n\nCRITERIOS DE ÉXITO\n" + "\n".join(f"- {c}" for c in criteria) if criteria else "")


def _state(task: dict[str, Any]) -> str:
    """Quien sigue tiene que saber con qué fallos recibe lo anterior: si no, lo cuenta como perfecto."""
    if task["status"] != "completed":
        return "NO SE COMPLETÓ"
    audit = task.get("audit") or {}
    return (
        f"terminada CON FALLOS: {clip('; '.join(audit['issues']), 400)}" if audit.get("issues") and not audit["approved"] else "terminada"
    )


def assignment(
    goal: str,
    criteria: list[str],
    task: dict[str, Any],
    position: tuple[int, int],
    inputs: list[dict[str, Any]],
    others: list[dict[str, Any]],
    files: list[str],
    tools: list[str],
) -> str:
    """Todo lo que un agente necesita para trabajar solo, y lo que no le toca: sin saberlo, se adelantaba y lo hacía él."""
    parts = [objective(goal, criteria)] if position[1] > 1 else []
    parts.append(f"TU ENCARGO{f' ({position[0]} de {position[1]})' if position[1] > 1 else ''}: {task['title']}\n{task['instructions']}")
    if task["deliverable"]:
        parts.append(f"RESULTADO ESPERADO\n{task['deliverable']}")
    if others:
        parts.append(
            "OTRAS TAREAS DEL PLAN (no las hagas en esta)\n"
            + "\n".join(f"- {o['title']}{f': {clip(o["deliverable"], 160)}' if o['deliverable'] else ''} ({o['agent_id']})" for o in others)
        )
    if inputs:
        direct = set(task["depends_on"])
        share = max(1200, 6500 // max(1, len(direct)))
        parts.append(
            "RESULTADOS DE TAREAS ANTERIORES\n"
            + "\n\n".join(
                f"## {i['title']} ({i['agent_id']}, {_state(i)})\n"
                f"{clip(i['output'] or 'Sin resultado', share if i['key'] in direct else 700)}"
                for i in inputs
            )
        )
    how = " (están en tu espacio de trabajo: léelos con files_read)" if files and "files_read" in tools else ""
    parts.append(f"ARCHIVOS DISPONIBLES{how}: {', '.join(files) if files else 'ninguno todavía'}")
    parts.append("Cuando termines, responde con el resultado y el nombre exacto de los archivos que hayas creado.")
    return "\n\n".join(parts)


def excerpt(text: str, limit: int) -> str:
    """Un extracto que no parezca un trabajo a medias: el auditor rechazaba documentos completos por «estar cortados»."""
    omitted = f"{len(text) - limit:,}".replace(",", ".")
    return clip(text, limit, f"\n\n[… AQUÍ EL PROGRAMA OMITE {omitted} CARACTERES PARA ABREVIAR. El original está completo …]\n\n")


def _fell(call: dict[str, Any]) -> bool:
    return call["status"] != "ok" or re.search(r"Código de salida: [1-9]", call["summary"]) is not None


def log(calls: list[dict[str, Any]]) -> str:
    """Cómo ha quedado cada cosa. Con el historial entero, el auditor rechazaba trabajos por fallos ya corregidos."""
    what = [("files_write" if c["tool"] == "files_edit" else c["tool"], c.get("about", "")) for c in calls]
    kept = [c for i, c in enumerate(calls) if what[i] not in what[i + 1 :] or not (what[i][1] or _fell(c))]
    return "\n".join(f"- {c['tool']} ({c['status']}): {c['summary']}" for c in kept[-12:]) or "- Ninguna"


def evidence(checks: list[dict[str, Any]]) -> str:
    return (
        "\n".join(f"- [{'OK' if c['ok'] else 'FALLO'}] {c['name']}{': ' + c['detail'] if c['detail'] else ''}" for c in checks)
        or "- Ninguna aplicable"
    )
