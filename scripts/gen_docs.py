"""Escribe docs/API.md y docs/TOOLS.md a partir del código, para que no puedan mentir.

    backend/.venv/bin/python scripts/gen_docs.py           escribe los dos archivos
    backend/.venv/bin/python scripts/gen_docs.py --check   falla si están anticuados (lo usa tests/test_docs.py)
"""

from __future__ import annotations

import dataclasses
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jarvis.agents.registry import AgentIn  # noqa: E402
from jarvis.api.app import create_app  # noqa: E402
from jarvis.automations.engine import AutomationIn  # noqa: E402
from jarvis.bootstrap import build  # noqa: E402
from jarvis.core.config import Config  # noqa: E402
from jarvis.core.settings import SECTIONS  # noqa: E402
from jarvis.orchestrator.plan import MissionPlan  # noqa: E402
from jarvis.projects.service import ProjectIn, TaskIn  # noqa: E402
from jarvis.tools.registry import LEVEL_NAMES  # noqa: E402

NOTICE = "<!-- Generado por scripts/gen_docs.py. No lo edites a mano: cambia el código y vuelve a generarlo. -->\n"

WHAT = {
    # Sistema
    "GET /api/health": "Única ruta sin sesión. Solo dice que JARVIS está vivo y su versión.",
    "GET /api/overview": "Todo lo que muestra el Command Center: misiones abiertas, autorizaciones, tareas, automatizaciones y avisos.",
    "GET /api/resources": "Procesador, memoria, disco y modelos cargados en este momento.",
    "GET /api/metrics": "Uso y rendimiento de modelos y herramientas en las últimas `hours` horas.",
    "GET /api/events": "Registro de actividad, de lo más reciente a lo más antiguo. Devuelve `{items, more}`; para seguir, pasa en `before` el último `id`. Grupos: `agents`, `decisions`, `errors`, `automations`, `data`, `system`.",
    "GET /api/tool-calls": "Cada uso de una herramienta, con argumentos, nivel, estado, duración y autorización.",
    "GET /api/search": "Busca a la vez en conversaciones, proyectos, tareas, documentos, recuerdos, misiones, archivos y automatizaciones.",
    "GET /api/notifications": "Avisos.",
    "POST /api/notifications/read": "Marca avisos como leídos. `ids: null` los marca todos.",
    "GET /api/doctor": "Comprueba de verdad cada pieza y dice qué hacer si algo falta.",
    "GET /api/backups": "Copias de la base de datos.",
    "POST /api/backups": "Hace una copia de la base de datos ahora.",
    # Chat
    "GET /api/conversations": "Lista de conversaciones.",
    "POST /api/conversations": "Crea una conversación. `private: true` no lee ni escribe en la memoria.",
    "GET /api/conversations/{conversation_id}": "La conversación con sus mensajes en `items`, y los pasos, fuentes y archivos de cada respuesta.",
    "PATCH /api/conversations/{conversation_id}": "Cambia el título, la fija, la archiva o la asigna a un proyecto.",
    "DELETE /api/conversations/{conversation_id}": "La elimina con sus mensajes.",
    "POST /api/conversations/{conversation_id}/messages": "Envía un mensaje. Responde al instante con `{user, assistant, run_id}`; el texto llega por el WebSocket (`chat.delta`).",
    "POST /api/messages/{message_id}/regenerate": "Vuelve a responder al mismo mensaje.",
    "POST /api/chat/{run_id}/stop": "Detiene la respuesta en curso y conserva lo escrito.",
    "GET /api/conversations/{conversation_id}/export": "La conversación en Markdown.",
    # Agentes
    "GET /api/agents": "El equipo, con lo que hace cada uno ahora mismo y sus cifras.",
    "POST /api/agents": "Crea un agente propio.",
    "GET /api/agents/{agent_id}": "Ficha completa: instrucciones, herramientas, historial y rendimiento.",
    "PATCH /api/agents/{agent_id}": "Cambia cualquier campo de un agente.",
    "DELETE /api/agents/{agent_id}": "Elimina un agente propio. Los siete de fábrica solo se pueden desactivar.",
    "POST /api/agents/{agent_id}/reset": "Devuelve un agente de fábrica a su configuración original.",
    "POST /api/agents/{agent_id}/assign": "Le encarga un trabajo suelto. Devuelve la misión de una tarea que se ha creado.",
    "GET /api/tools": "Herramientas disponibles, con su nivel y sus parámetros.",
    # Misiones
    "GET /api/runs": "Misiones y encargos. `status=active` devuelve solo los abiertos.",
    "POST /api/runs": "Inicia una misión: JARVIS planifica, reparte, ejecuta, audita y presenta.",
    "GET /api/runs/{run_id}": "Todo sobre una misión: plan, tareas, pasos, mensajes entre agentes, archivos y consumo.",
    "DELETE /api/runs/{run_id}": "Elimina una misión terminada. Si sigue abierta responde 409.",
    "POST /api/runs/{run_id}/pause": "La pausa guardando el punto exacto.",
    "POST /api/runs/{run_id}/resume": "La reanuda, también si falló o se quedó sin presupuesto.",
    "POST /api/runs/{run_id}/cancel": "La cancela.",
    "PUT /api/runs/{run_id}/plan": "Sustituye el plan mientras espera tu visto bueno.",
    "GET /api/approvals": "Autorizaciones. `status=all` incluye las ya resueltas.",
    "POST /api/approvals/{approval_id}": "Responde a una autorización. `scope: run` la extiende al resto de la misión, si el permiso lo admite.",
    "GET /api/artifacts": "Archivos creados por los agentes.",
    "GET /api/artifacts/{artifact_id}": "Ficha del archivo y, si se puede leer como texto, su contenido.",
    "GET /api/artifacts/{artifact_id}/file": "El archivo. `download=true` fuerza la descarga.",
    "POST /api/artifacts/{artifact_id}/reveal": "Lo muestra en el Finder.",
    "POST /api/artifacts/{artifact_id}/knowledge": "Guarda una copia en Conocimiento para poder consultarla y citarla.",
    # Proyectos
    "GET /api/projects": "Proyectos con su avance, estado de salud y fin previsto.",
    "POST /api/projects": "Crea un proyecto vacío.",
    "POST /api/projects/propose": "De una frase a un plan con tareas y dependencias. No crea nada hasta que lo aceptas.",
    "POST /api/projects/from-plan": "Crea el proyecto a partir de un plan aceptado (y quizá corregido).",
    "GET /api/projects/{project_id}": "Proyecto con sus tareas, salud, archivos, documentos y actividad.",
    "PATCH /api/projects/{project_id}": "Cambia cualquier campo.",
    "DELETE /api/projects/{project_id}": "Elimina el proyecto y sus tareas.",
    "GET /api/projects/{project_id}/timeline": "Calendario calculado: inicio y fin de cada tarea, camino crítico y retrasos.",
    "GET /api/projects/{project_id}/history": "Todo lo que ha cambiado, quién y cuándo.",
    "POST /api/projects/{project_id}/report": "Genera el informe del proyecto con sus datos reales.",
    "GET /api/tasks": "Tareas de todos los proyectos.",
    "POST /api/projects/{project_id}/tasks": "Añade una tarea.",
    "GET /api/tasks/{task_id}": "Tarea con sus subtareas, dependencias, encargos e historial.",
    "PATCH /api/tasks/{task_id}": "Cambia cualquier campo. Rechaza dependencias circulares.",
    "DELETE /api/tasks/{task_id}": "La elimina con sus subtareas.",
    "POST /api/tasks/{task_id}/run": "Encarga la tarea a un agente. Al terminar guarda el resultado: queda hecha, o «En revisión» si el auditor pone reservas. 409 si sus dependencias no están terminadas.",
    # Automatizaciones
    "GET /api/automations": "Automatizaciones con su próxima cita y última ejecución.",
    "POST /api/automations": "Crea una automatización, siempre desactivada.",
    "GET /api/automations/catalog": "Bloques, sucesos y biblioteca de flujos listos para usar.",
    "POST /api/automations/check": "Revisa un flujo sin guardarlo: `{problems, sensitive}`.",
    "POST /api/automations/draft": "Convierte una frase en un borrador de flujo.",
    "POST /api/automations/library/{template_id}": "Copia un flujo de la biblioteca.",
    "GET /api/automations/{automation_id}": "Automatización con su flujo e historial.",
    "PATCH /api/automations/{automation_id}": "Cambia cualquier campo. Modificar el flujo retira las autorizaciones previas.",
    "DELETE /api/automations/{automation_id}": "La elimina con su historial.",
    "POST /api/automations/{automation_id}/enable": "La activa. `authorize` lista los bloques sensibles que autorizas de antemano.",
    "POST /api/automations/{automation_id}/disable": "La desactiva.",
    "POST /api/automations/{automation_id}/run": "La ejecuta ahora. `payload` simula los datos del disparador.",
    "GET /api/automation-runs": "Historial de ejecuciones.",
    "GET /api/automation-runs/{run_id}": "Una ejecución bloque a bloque: entrada, salida, intentos y errores.",
    "POST /api/automation-runs/{run_id}/cancel": "La cancela.",
    "POST /api/automation-runs/{run_id}/retry": "Continúa desde el bloque que falló, sin repetir lo hecho.",
    # Conocimiento
    "GET /api/documents": "Documentos, carpetas, formatos admitidos y ruta de la bandeja de entrada.",
    "POST /api/documents": "Sube archivos (multipart). Cada uno se acepta o se rechaza por separado: `{documents, rejected}`.",
    "GET /api/documents/{document_id}": "Ficha y estado de lectura.",
    "PATCH /api/documents/{document_id}": "Cambia el título, la carpeta o el proyecto.",
    "DELETE /api/documents/{document_id}": "Lo elimina con su archivo, sus fragmentos y sus vectores.",
    "POST /api/documents/{document_id}/reindex": "Lo vuelve a leer.",
    "GET /api/documents/{document_id}/chunks": "Texto leído, por fragmentos.",
    "GET /api/documents/{document_id}/file": "El archivo original.",
    "POST /api/inbox/reveal": "Abre la bandeja de entrada en el Finder.",
    "GET /api/knowledge/search": "Búsqueda por palabras y significado. `semantic: false` indica que falta el modelo de búsqueda y solo se han usado palabras.",
    # Memoria
    "GET /api/memories": "Recuerdos y recuento por tipo y estado.",
    "POST /api/memories": "Guarda un recuerdo. Rechaza contraseñas, claves y tarjetas.",
    "GET /api/memories/search": "Busca en la memoria.",
    "GET /api/memories/export": "Todo lo que JARVIS recuerda, en un archivo legible.",
    "POST /api/memories/forget": "Borra toda la memoria o un tipo. Exige `confirm: \"OLVIDAR\"`.",
    "GET /api/memories/{memory_id}": "Recuerdo con su origen, historial y versiones anteriores.",
    "PATCH /api/memories/{memory_id}": "Lo corrige.",
    "DELETE /api/memories/{memory_id}": "Lo borra para siempre.",
    "POST /api/memories/{memory_id}/restore": "Vuelve a dar por cierto un recuerdo sustituido o caducado",
    "POST /api/memories/{memory_id}/confirm": "Da por bueno un recuerdo propuesto o por revisar.",
    "POST /api/memories/{memory_id}/resolve": "Resuelve una contradicción: quedarse con el nuevo, el antiguo o ambos.",
    # Ajustes y modelos
    "GET /api/settings": "Todos los ajustes.",
    "PATCH /api/settings/{section}": "Cambia una sección. Los niveles 2 y 4 no admiten `auto`.",
    "GET /api/models": "Modelos instalados, catálogo, descargas y quién usa cada uno.",
    "POST /api/models/download": "Descarga o continúa la descarga de un modelo del registro de Ollama.",
    "POST /api/models/download/cancel": "Para la descarga. Lo descargado se conserva.",
    "POST /api/models/unload": "Libera la memoria que ocupa. Se volverá a cargar cuando haga falta.",
    "POST /api/models/test": "Prueba una configuración: devuelve la respuesta y la velocidad.",
    "POST /api/integrations/web/test": "Consulta real a una fuente, para comprobar que funciona.",
    # Voz
    "GET /api/voice/status": "Qué hay disponible: voz, transcripción y permiso de micrófono.",
    "GET /api/voice/voices": "Voces en español instaladas en el Mac.",
    "POST /api/voice/transcribe": "Transcribe un audio (cuerpo binario). 403 si no has autorizado el micrófono en Ajustes.",
    "POST /api/voice/speak": "Devuelve el texto hablado en WAV.",
    "POST /api/voice/interrupt": "Calla la lectura en curso.",
    "GET /api/voice/history": "Historial de voz. Los audios no se guardan, solo el texto.",
    "DELETE /api/voice/history": "Borra el historial de voz.",
}
SAME_AS = {  # cuerpos parciales: aceptan cualquier campo de este modelo
    "PATCH /api/agents/{agent_id}": AgentIn,
    "PATCH /api/projects/{project_id}": ProjectIn,
    "PATCH /api/tasks/{task_id}": TaskIn,
    "PATCH /api/automations/{automation_id}": AutomationIn,
}

INTRO = """# API

JARVIS se maneja entero por HTTP: la interfaz usa exactamente estas rutas. Con JARVIS en marcha, el esquema para máquinas está en `/api/openapi.json`.

## Cómo llamar

Escucha solo en `http://127.0.0.1:8420`. Cada petición necesita la clave de sesión, que está en `data/session.key` y solo puede leer tu usuario:

```bash
curl -s -H "Authorization: Bearer $(cat data/session.key)" http://127.0.0.1:8420/api/overview
```

El navegador no usa esa clave a mano: recibe una cookie `HttpOnly` y `SameSite=Strict` al abrir la página. Las peticiones de otros sitios web se rechazan ([SECURITY.md](SECURITY.md)).

- Los cuerpos son JSON salvo donde se indique. Límite: 4 MB; 210 MB al subir documentos o audio.
- Las fechas van en ISO 8601 y UTC; los días sueltos (`due_date`), en `AAAA-MM-DD`.
- Los errores tienen siempre la misma forma, con un mensaje en español listo para mostrar:

```json
{"code": "invalid", "message": "Descripción del problema", "details": []}
```

| Código HTTP | Significa |
|---|---|
| 400, 422 | Datos no válidos; `details` dice qué campo |
| 401 | Falta la clave de sesión o no es la actual |
| 403 | Bloqueado por permisos, por origen o por un ajuste desactivado |
| 404 | No existe |
| 409 | El estado actual no lo permite: ya está en marcha, tiene dependencias pendientes… |
| 413 | Demasiado grande |
| 421 | El nombre del servidor no es el de este Mac |
| 502, 503 | Falla o falta un servicio: modelo sin descargar, web inaccesible… |

## En directo

`ws://127.0.0.1:8420/api/ws` emite cada suceso como JSON: `{id, ts, type, level, message, actor, run_id, project_id, data}`. Los más útiles: `chat.delta` (texto que va llegando) y `chat.message` (mensaje terminado), `run.status`, `run.step`, `run.task`, `tool.started`, `tool.finished`, `approval.requested`, `approval.resolved`, `document.indexed`, `memory.saved`, `automation.started` y `automation.node`. Si un cliente se queda atrás recibe `system.resync`: el estado de verdad está siempre en las rutas GET.

## Ejemplo: una misión de principio a fin

```bash
KEY="Authorization: Bearer $(cat data/session.key)"; API=http://127.0.0.1:8420/api
curl -s -H "$KEY" -H 'Content-Type: application/json' $API/runs -d '{"goal": "Compara mis tres últimos presupuestos y escribe comparativa.md"}'
curl -s -H "$KEY" "$API/approvals"                                             # ¿espera tu visto bueno?
curl -s -H "$KEY" -H 'Content-Type: application/json' $API/approvals/ID -d '{"approve": true}'
curl -s -H "$KEY" $API/runs/ID                                                 # estado, resultado y archivos
```
"""


def _type(schema: dict[str, Any], defs: dict[str, Any]) -> str:
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        target = defs.get(name, {})
        return _type(target, defs) if "enum" in target else "objeto" if target.get("type") == "object" else name
    if "enum" in schema:
        return " · ".join(f"`{v}`" for v in schema["enum"])
    if "const" in schema:
        return f"`{schema['const']}`"
    if options := schema.get("anyOf"):
        kinds = [_type(o, defs) for o in options if o.get("type") != "null"]
        return " o ".join(dict.fromkeys(kinds)) + (" o null" if any(o.get("type") == "null" for o in options) else "")
    if schema.get("type") == "array":
        return f"lista de {_type(schema.get('items', {}), defs)}"
    kind = {"string": "texto", "integer": "entero", "number": "número", "boolean": "sí/no", "object": "objeto"}.get(schema.get("type", ""), "valor")
    low, high = schema.get("minimum"), schema.get("maximum")
    if low is not None and high is not None:
        kind += f" {low:g}–{high:g}" if high < 100_000 else f" {low:g}–{int(high)}"
    elif schema.get("maxLength"):
        kind += f" ≤ {schema['maxLength']}"
    return kind


def _fields(schema: dict[str, Any], defs: dict[str, Any], partial: bool = False) -> str:
    required = set(schema.get("required", []))
    parts = [f"`{name}`{'' if partial or name not in required else '*'}: {_type(field, defs)}" for name, field in schema.get("properties", {}).items()]
    return "; ".join(parts)


def _body(operation: dict[str, Any], key: str, defs: dict[str, Any]) -> str:
    if model := SAME_AS.get(key):
        schema = model.model_json_schema()
        return "Cualquiera de: " + _fields(schema, schema.get("$defs", {}), partial=True)
    if key == "PATCH /api/settings/{section}":
        return "Los campos de esa sección, más abajo"
    if key.startswith("PUT "):
        schema = MissionPlan.model_json_schema()
        return _fields(schema, schema.get("$defs", {}))
    if key == "POST /api/voice/transcribe":
        return "Audio en cualquier formato que lea ffmpeg"
    for content in (operation.get("requestBody", {}).get("content") or {}).values():
        schema = content.get("schema", {})
        if "$ref" in schema:
            schema = defs[schema["$ref"].rsplit("/", 1)[-1]]
        return _fields(schema, defs).replace("lista de texto", "lista de archivos", 1) if key == "POST /api/documents" else _fields(schema, defs)
    return ""


def _cell(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", r"`\g<0>`", text)  # un ejemplo de imagen, no una imagen
    return text.replace("|", "\\|").replace("\n", " ")


def api(app: Any) -> str:
    spec = app.openapi()
    defs = spec["components"]["schemas"]
    groups: dict[str, list[str]] = defaultdict(list)
    missing = []
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            key = f"{method.upper()} {path}"
            if key not in WHAT:
                missing.append(key)
                continue
            query = [f"`{p['name']}`: {_type(p['schema'], defs)}" for p in operation.get("parameters", []) if p["in"] == "query"]
            sent = "; ".join(query) or _body(operation, key, defs)
            groups[operation["tags"][0]].append(f"| `{method.upper()} {path.removeprefix('/api')}` | {_cell(WHAT[key])} | {_cell(sent)} |")
    known = {f"{m.upper()} {p}" for p, ops in spec["paths"].items() for m in ops}
    if missing or (extra := set(WHAT) - known):
        raise SystemExit(f"Rutas sin explicar en scripts/gen_docs.py: {missing or ''} · Explicadas que ya no existen: {sorted(extra) if not missing else ''}")
    out = [NOTICE, INTRO, "## Rutas\n\nTodas empiezan por `/api`. Un asterisco marca los campos obligatorios.\n"]
    for tag, rows in groups.items():
        out.append(f"### {tag}\n\n| Ruta | Qué hace | Parámetros o cuerpo |\n|---|---|---|\n" + "\n".join(rows) + "\n")
    out.append("## Ajustes\n\nSecciones de `PATCH /api/settings/{section}`.\n\n| Sección | Campos |\n|---|---|")
    for name, model in SECTIONS.items():
        schema = model.model_json_schema()
        out.append(f"| `{name}` | {_cell(_fields(schema, schema.get('$defs', {}), partial=True))} |")
    return "\n".join(out) + "\n"


def tools(services: Any) -> str:
    out = [
        NOTICE,
        "# Herramientas\n\nLo único que un agente puede hacer es usar estas herramientas. Cada una valida sus parámetros, comprueba el permiso, tiene un tiempo máximo y deja "
        "registro. El nivel decide si se ejecuta sola o te pregunta ([SECURITY.md](SECURITY.md)); para añadir una nueva, mira [ARCHITECTURE.md](ARCHITECTURE.md#ampliar-jarvis).\n",
    ]
    users = defaultdict(list)
    for agent in services.agents.list():
        for name in agent["tools"]:
            users[name].append(agent["name"])
    every = [services.tools.get(n) for n in services.tools._tools]
    for level in sorted({t.level for t in every}):
        out.append(f"## Nivel {level}: {LEVEL_NAMES[level].lower()}\n\n| Herramienta | Qué hace | Parámetros | La usan |\n|---|---|---|---|")
        for tool in sorted((t for t in every if t.level == level), key=lambda t: t.name):
            schema = tool.params.model_json_schema()
            notes = " Sube al nivel 2 si el archivo ya existe." if tool.dynamic_level else ""
            notes += " Requiere activar la integración web." if tool.integration == "web" else ""
            out.append(
                f"| **{tool.title}** `{tool.name}` | {_cell(tool.description + notes)} | {_cell(_fields(schema, schema.get('$defs', {}))) or '—'} | {', '.join(users[tool.name]) or '—'} |"
            )
        out.append("")
    return "\n".join(out)


def generate() -> dict[Path, str]:
    with tempfile.TemporaryDirectory() as folder:
        config = dataclasses.replace(Config.load({}), data_dir=Path(folder), manage_ollama=False, background_jobs=False)
        config.ensure_dirs()
        return {ROOT / "docs" / "API.md": api(create_app(config)), ROOT / "docs" / "TOOLS.md": tools(build(config))}


def main() -> int:
    stale = []
    for path, text in generate().items():
        if "--check" in sys.argv:
            if not path.exists() or path.read_text() != text:
                stale.append(path.name)
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            print(f"{path.relative_to(ROOT)}: {len(text.splitlines())} líneas")
    if stale:
        print(f"Anticuados: {', '.join(stale)}. Ejecuta: backend/.venv/bin/python scripts/gen_docs.py", file=sys.stderr)
    return bool(stale)


if __name__ == "__main__":
    sys.exit(main())
