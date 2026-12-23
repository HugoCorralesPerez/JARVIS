"""Flujos listos para usar. Se crean desactivados: el usuario los revisa y los enciende."""

from __future__ import annotations

from typing import Any


def _flow(*steps: tuple[str, str, dict[str, Any]], branches: dict[int, str] | None = None) -> dict[str, Any]:
    """Encadena nodos en línea recta. `branches` indica por qué rama sale cada nodo (por posición)."""
    nodes = [
        {"id": f"n{i}", "type": type_, "label": label, "config": config, "position": {"x": 80 + (i - 1) * 350, "y": 200}}
        for i, (type_, label, config) in enumerate(steps, 1)
    ]
    edges = [{"id": f"e{i}", "source": f"n{i}", "target": f"n{i + 1}", "branch": (branches or {}).get(i, "")} for i in range(1, len(steps))]
    return {"nodes": nodes, "edges": edges}


LIBRARY: list[dict[str, Any]] = [
    {
        "id": "reminder",
        "name": "Recordarme algo",
        "description": "Un aviso el día y a la hora que elijas. También puedes pedirlo en el chat: «recuérdame llamar al gestor mañana a las 9».",
        "graph": _flow(
            ("trigger.once", "El día y la hora", {"at": ""}),
            ("action.notify", "Avisarme", {"title": "Escribe aquí qué hay que recordar", "body": "", "level": "info", "desktop": True}),
        ),
    },
    {
        "id": "daily-brief",
        "name": "Resumen de cada mañana",
        "description": "Cada día a las 9:00, el Gestor revisa tus proyectos y te avisa de lo urgente.",
        "graph": _flow(
            ("trigger.schedule", "Cada día a las 9:00", {"cron": "0 9 * * *"}),
            (
                "action.agent",
                "El Gestor revisa el día",
                {
                    "agent_id": "manager",
                    "audit": False,
                    "task": "Prepara mi resumen del {{now.date}}: qué está vencido, qué vence esta semana, qué está bloqueado y las tres tareas "
                    "por las que debería empezar hoy. Consulta los datos reales. Máximo 150 palabras.",
                },
            ),
            ("action.notify", "Avisarme", {"title": "Tu día, {{now.date}}", "body": "{{nodes.n2.text}}", "level": "info"}),
        ),
    },
    {
        "id": "analyze-document",
        "name": "Analizar documentos nuevos",
        "description": "Cuando añades un documento, el Investigador lo resume y extrae fechas, cifras y tareas pendientes.",
        "graph": _flow(
            ("trigger.document", "Al añadir un documento", {}),
            (
                "action.agent",
                "Analizar el documento",
                {
                    "agent_id": "researcher",
                    "task": "Lee el documento «{{trigger.document.title}}» de la base de conocimiento con knowledge_read (document={{trigger.document.id}}). "
                    "Devuelve: de qué trata en dos frases, los cinco puntos clave con cita, fechas y cifras importantes, y acciones que debería tomar yo.",
                },
            ),
            (
                "action.notify",
                "Avisarme",
                {"title": "Documento analizado: {{trigger.document.title}}", "body": "{{nodes.n2.text}}", "level": "success"},
            ),
        ),
    },
    {
        "id": "chain-agents",
        "name": "Encadenar dos agentes",
        "description": "Cuando el Investigador termina un encargo, el Estratega convierte sus hallazgos en un plan de acción.",
        "graph": _flow(
            (
                "trigger.event",
                "Cuando termina el Investigador",
                {"event": "run.completed", "filters": [{"field": "run.agent_id", "op": "equals", "value": "researcher"}]},
            ),
            (
                "action.agent",
                "El Estratega propone un plan",
                {
                    "agent_id": "strategist",
                    "task": "El Investigador ha terminado «{{trigger.run.title}}» con este resultado: {{trigger.run.result}}\n\n"
                    "Propón un plan de acción breve: tres pasos, responsable, plazo y principal riesgo.",
                },
            ),
            (
                "action.notify",
                "Avisarme",
                {"title": "Plan a partir de: {{trigger.run.title}}", "body": "{{nodes.n2.text}}", "level": "success"},
            ),
        ),
    },
    {
        "id": "notify-errors",
        "name": "Avisar si algo falla",
        "description": "Si una misión o un agente no puede terminar, recibes un aviso con el motivo.",
        "graph": _flow(
            ("trigger.event", "Cuando algo falla", {"event": "run.failed", "filters": []}),
            ("action.notify", "Avisarme", {"title": "Ha fallado: {{trigger.run.title}}", "body": "{{trigger.message}}", "level": "error"}),
        ),
    },
    {
        "id": "project-report",
        "name": "Informe al completar un proyecto",
        "description": "Cuando marcas un proyecto como completado, se genera y guarda su informe final.",
        "graph": _flow(
            ("trigger.event", "Cuando se completa un proyecto", {"event": "project.completed", "filters": []}),
            ("action.report", "Generar el informe", {"project_id": "{{trigger.project.id}}"}),
            (
                "action.notify",
                "Avisarme",
                {"title": "Informe listo: {{trigger.project.name}}", "body": "Guardado en {{nodes.n2.path}}", "level": "success"},
            ),
        ),
    },
    {
        "id": "invoice-inbox",
        "name": "Archivar facturas con visto bueno",
        "description": "Si llega una factura a la bandeja de entrada, propone la tarea de pagarla y espera tu confirmación.",
        "graph": {
            "nodes": [
                {
                    "id": "n1",
                    "type": "trigger.document",
                    "label": "Llega un documento",
                    "config": {"inbox_only": True},
                    "position": {"x": 80, "y": 220},
                },
                {
                    "id": "n2",
                    "type": "logic.condition",
                    "label": "¿Es una factura?",
                    "position": {"x": 430, "y": 220},
                    "config": {"left": "{{trigger.document.filename}}", "op": "contains", "right": "factura"},
                },
                {
                    "id": "n3",
                    "type": "action.agent",
                    "label": "Leer importe y vencimiento",
                    "position": {"x": 780, "y": 140},
                    "config": {
                        "agent_id": "researcher",
                        "audit": False,
                        "task": "Lee «{{trigger.document.title}}» con knowledge_read (document={{trigger.document.id}}) y responde solo: "
                        "proveedor, importe total y fecha de vencimiento.",
                    },
                },
                {
                    "id": "n4",
                    "type": "logic.approval",
                    "label": "¿Crear la tarea?",
                    "position": {"x": 1130, "y": 140},
                    "config": {"message": "¿Creo la tarea de pago? {{nodes.n3.text}}"},
                },
                {
                    "id": "n5",
                    "type": "action.task",
                    "label": "Crear tarea de pago",
                    "position": {"x": 1480, "y": 140},
                    "config": {
                        "project_id": "",
                        "title": "Pagar {{trigger.document.title}}",
                        "description": "{{nodes.n3.text}}",
                        "priority": "high",
                    },
                },
            ],
            "edges": [
                {"id": "e1", "source": "n1", "target": "n2", "branch": ""},
                {"id": "e2", "source": "n2", "target": "n3", "branch": "true"},
                {"id": "e3", "source": "n3", "target": "n4", "branch": ""},
                {"id": "e4", "source": "n4", "target": "n5", "branch": "approved"},
            ],
        },
    },
]
