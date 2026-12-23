"""Un Ollama de mentira para probar la interfaz de punta a punta sin GPU ni esperas.

Habla el mismo protocolo HTTP que el de verdad, así que JARVIS no nota la diferencia: el conector, las herramientas,
los permisos y el entorno aislado son los reales. Solo se usa en las pruebas; la aplicación nunca lo arranca.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from conftest import vector

app = FastAPI()
PAUSE = float(os.environ.get("FAKE_PAUSE", "0.02"))
MODELS = [
    ("qwen3.5:4b-q4_K_M", 3_320_000_000, "4.7B", "Q4_K_M", ["completion", "tools"]),
    ("qwen3.5:9b-q4_K_M", 6_550_000_000, "9.7B", "Q4_K_M", ["completion", "tools"]),
    ("embeddinggemma:300m", 622_000_000, "300M", "BF16", ["embedding"]),
]


@app.get("/api/version")
def version() -> dict[str, str]:
    return {"version": "simulado"}


@app.get("/api/tags")
def tags() -> dict[str, Any]:
    return {
        "models": [
            {"name": n, "size": s, "details": {"parameter_size": p, "quantization_level": q}, "capabilities": c} for n, s, p, q, c in MODELS
        ]
    }


@app.get("/api/ps")
def running() -> dict[str, Any]:
    return {"models": [{"name": MODELS[0][0], "size": 4_100_000_000}]}


@app.post("/api/generate")
def generate() -> dict[str, Any]:
    return {"done": True}


@app.post("/api/embed")
async def embed(request: Request) -> dict[str, Any]:
    return {"embeddings": [vector(t) for t in (await request.json())["input"]]}


PLAN = {
    "summary": "El Investigador reúne lo que ya sabes, el Analista hace los cálculos y el Estratega redacta el informe.",
    "success_criteria": ["El informe existe y se puede abrir", "Las cifras salen de un cálculo comprobable"],
    "tasks": [
        {
            "title": "Reunir lo que hay en tus documentos",
            "agent": "researcher",
            "instructions": "Busca en la base de conocimiento lo relacionado con el objetivo y resume los puntos con su fuente.",
            "deliverable": "Resumen con fuentes",
            "depends_on": [],
        },
        {
            "title": "Calcular las cifras clave",
            "agent": "analyst",
            "instructions": "Calcula con un programa la suma de los números del 1 al 100 y explica el resultado.",
            "deliverable": "La cifra y cómo se obtiene",
            "depends_on": [],
        },
        {
            "title": "Redactar el informe",
            "agent": "strategist",
            "instructions": "Redacta un informe breve con lo que han encontrado los demás y una recomendación.",
            "deliverable": "informe.md",
            "depends_on": [1, 2],
        },
    ],
}
PROJECT = {
    "name": "Tienda de cerámica",
    "description": "Poner en marcha una tienda en línea de piezas hechas a mano.",
    "objectives": ["Catálogo publicado", "Primeras diez ventas"],
    "tasks": [
        {"title": "Elegir las veinte piezas del catálogo", "description": "Lista cerrada con medidas y precio", "agent": "", "priority": "high", "estimate_hours": 6, "depends_on": [], "subtasks": ["Medir cada pieza", "Fijar precios"]},
        {"title": "Investigar plataformas de venta", "description": "Comparativa de tres opciones con costes", "agent": "researcher", "priority": "medium", "estimate_hours": 4, "depends_on": [], "subtasks": []},
        {"title": "Redactar las fichas de producto", "description": "Una ficha por pieza", "agent": "strategist", "priority": "medium", "estimate_hours": 10, "depends_on": [1], "subtasks": []},
        {"title": "Publicar el catálogo", "description": "Tienda abierta y probada", "agent": "", "priority": "critical", "estimate_hours": 8, "depends_on": [2, 3], "subtasks": []},
    ],
}
DRAFT = {
    "name": "Repaso de los lunes",
    "description": "Cada lunes a las 8:00 el Gestor prepara la semana.",
    "trigger": "schedule",
    "cron": "0 8 * * 1",
    "event": "",
    "steps": [
        {"kind": "agent", "agent": "manager", "text": "Prepara el plan de la semana con las tareas que vencen antes del domingo.", "title": "El Gestor prepara la semana"},
        {"kind": "notify", "agent": "", "text": "{{nodes.n2.text}}", "title": "Tu semana"},
    ],
}


def structured(schema: dict[str, Any], text: str) -> dict[str, Any]:
    fields = schema.get("properties", {})
    if "success_criteria" in fields:
        return PLAN
    if "approved" in fields:
        return {"approved": True, "points": [{"asked": "Que cumpla el encargo", "found": "Está completo", "met": True}], "issues": [], "corrections": ""}
    if "memories" in fields:
        found = re.search(r"[Pp]refiero ([^.\n]+)", text)
        memory = {"type": "preference", "subject": "forma de responder", "content": f"Prefiere {found[1]}", "importance": 7, "valid_until": None} if found else None
        return {"memories": [memory] if memory else []}
    if set(fields) == {"title"}:
        return {"title": text.strip().split("\n")[-1].strip("«»")[:46] or "Conversación"}
    if "objectives" in fields:
        return PROJECT
    if "steps" in fields:
        return DRAFT
    if "relation" in fields:
        return {"relation": "contradice" if "mañana" in text and "tarde" in text else "independiente"}
    if "action" in fields:
        return {"action": "abort", "agent": "", "instructions": "", "reason": "Prueba"}
    return {}


def answer(messages: list[dict[str, Any]], tools: set[str]) -> tuple[str, dict[str, Any] | None]:
    """Devuelve el texto y, si toca, la herramienta que el modelo «decide» usar."""
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    text = messages[last_user]["content"]
    results = [m for m in messages[last_user + 1 :] if m["role"] == "tool"]
    low = text.lower()

    def use(name: str, **arguments: Any) -> tuple[str, dict[str, Any] | None]:
        return "", {"name": name, "arguments": arguments}

    if "tu equipo ha terminado" in messages[0]["content"].lower():
        return "El informe está listo en **informe.md**. La suma pedida es **5050** y la recomendación principal es empezar por el catálogo.", None
    if "resultado esperado\ninforme.md" in low:
        if not results:
            body = "# Informe\n\n## Conclusión\n\nConviene empezar por el catálogo.\n\n## Cifras\n\nLa suma de los números del 1 al 100 es 5050.\n"
            return use("document_create", path="informe.md", title="Informe", markdown=body)
        return "He creado informe.md con la conclusión, las cifras y la recomendación.", None
    if "recuérdame" in low and "reminder_create" in tools:
        if not results:
            return use("reminder_create", text="Llamar al gestor", date=(date.today() + timedelta(days=1)).isoformat(), time="09:00")
        return "Hecho: te avisaré **mañana a las 9:00** para llamar al gestor.", None
    if "quita el recordatorio" in low and "reminder_cancel" in tools:
        if not results:
            return use("reminder_cancel", reminder="gestor")
        return "El recordatorio ya no está.", None
    if "suma de los números" in low or "calcula" in low:
        if not results and "code_run" in tools:
            return use("code_run", code="total = sum(range(1, 101))\nprint(total)")
        if not results and "delegate" in tools:
            return use("delegate", agent="analyst", task="Calcula con un programa la suma de los números del 1 al 100")
        return "La suma de los números del 1 al 100 es **5050**. La he obtenido con un programa de dos líneas.", None
    if "base de conocimiento" in low or "documento" in low or "según mis" in low:
        if not results and "knowledge_search" in tools:
            return use("knowledge_search", query="fechas y presupuesto del lanzamiento")
        cite = " [1]" if results and "[1]" in results[-1]["content"] else ""
        return f"Según tus documentos, el lanzamiento está previsto para el 15 de marzo de 2027{cite}. El presupuesto aprobado es de 4.200 euros{cite}.", None
    if "misión" in low and "mission_start" in tools:
        if not results:
            return use("mission_start", goal=text.split(":", 1)[-1].strip() or text)
        return "He puesto al equipo a trabajar. Puedes seguir la misión en directo.", None
    if ("proyectos" in low or "tareas" in low) and "projects_overview" in tools:
        if not results:
            return use("projects_overview")
        return "Tienes trabajo en marcha. Lo más urgente es **cerrar el catálogo**: de él dependen las fichas de producto.", None
    if "tabla" in low or "código" in low:
        return (
            "Aquí tienes las dos cosas:\n\n| Opción | Coste | Plazo |\n|---|---:|---|\n| Propia | 0 € | 3 semanas |\n| Alquilada | 29 € | 2 días |\n\n"
            "```python\ndef saluda(nombre: str) -> str:\n    return f\"Hola, {nombre}\"\n```\n\n- La primera no tiene cuota.\n- La segunda es más rápida.",
            None,
        )
    return "Entendido. Puedo ayudarte a organizarlo: dime el objetivo y la fecha, y preparo un plan con tareas, responsables y dependencias.", None


@app.post("/api/chat")
async def chat(request: Request) -> Any:
    body = await request.json()
    messages = body["messages"]
    if body["model"] not in {m[0] for m in MODELS}:
        return JSONResponse({"error": f"model '{body['model']}' not found"}, status_code=404)
    if body.get("format"):
        text, call = json.dumps(structured(body["format"], messages[-1]["content"]), ensure_ascii=False), None
    else:
        text, call = answer(messages, {t["function"]["name"] for t in body.get("tools", [])})
    prompt = sum(len(m.get("content") or "") for m in messages) // 4

    async def stream() -> AsyncIterator[str]:
        if call:
            await asyncio.sleep(PAUSE * 12)
            yield json.dumps({"message": {"role": "assistant", "content": "", "tool_calls": [{"function": call}]}}) + "\n"
        pieces = re.findall(r"\S*\s*", text)[:-1] if not body.get("format") else [text]
        for piece in pieces:
            await asyncio.sleep(PAUSE)
            yield json.dumps({"message": {"role": "assistant", "content": piece}}, ensure_ascii=False) + "\n"
        yield json.dumps({"done": True, "done_reason": "stop", "prompt_eval_count": prompt, "eval_count": max(1, len(text) // 4)}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")
