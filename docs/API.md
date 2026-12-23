<!-- Generado por scripts/gen_docs.py. No lo edites a mano: cambia el código y vuelve a generarlo. -->

# API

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

## Rutas

Todas empiezan por `/api`. Un asterisco marca los campos obligatorios.

### Sistema

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /health` | Única ruta sin sesión. Solo dice que JARVIS está vivo y su versión. |  |
| `GET /overview` | Todo lo que muestra el Command Center: misiones abiertas, autorizaciones, tareas, automatizaciones y avisos. |  |
| `GET /resources` | Procesador, memoria, disco y modelos cargados en este momento. |  |
| `GET /metrics` | Uso y rendimiento de modelos y herramientas en las últimas `hours` horas. | `hours`: entero |
| `GET /events` | Registro de actividad, de lo más reciente a lo más antiguo. Devuelve `{items, more}`; para seguir, pasa en `before` el último `id`. Grupos: `agents`, `decisions`, `errors`, `automations`, `data`, `system`. | `group`: texto; `text`: texto; `run_id`: texto o null; `project_id`: texto o null; `before`: entero o null; `limit`: entero |
| `GET /tool-calls` | Cada uso de una herramienta, con argumentos, nivel, estado, duración y autorización. | `agent_id`: texto; `tool`: texto; `status`: texto; `level`: entero o null; `limit`: entero |
| `GET /search` | Busca a la vez en conversaciones, proyectos, tareas, documentos, recuerdos, misiones, archivos y automatizaciones. | `q`: texto |
| `GET /notifications` | Avisos. | `limit`: entero |
| `POST /notifications/read` | Marca avisos como leídos. `ids: null` los marca todos. | `ids`: lista de texto o null |
| `GET /doctor` | Comprueba de verdad cada pieza y dice qué hacer si algo falta. |  |
| `GET /backups` | Copias de la base de datos. |  |
| `POST /backups` | Hace una copia de la base de datos ahora. |  |

### Chat

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /conversations` | Lista de conversaciones. | `text`: texto; `archived`: sí/no; `project_id`: texto o null |
| `POST /conversations` | Crea una conversación. `private: true` no lee ni escribe en la memoria. | `agent_id`: texto; `project_id`: texto o null; `private`: sí/no; `title`: texto ≤ 120 |
| `GET /conversations/{conversation_id}` | La conversación con sus mensajes en `items`, y los pasos, fuentes y archivos de cada respuesta. |  |
| `PATCH /conversations/{conversation_id}` | Cambia el título, la fija, la archiva o la asigna a un proyecto. | `title`: texto ≤ 120 o null; `agent_id`: texto o null; `project_id`: texto o null; `private`: sí/no o null; `archived`: sí/no o null |
| `DELETE /conversations/{conversation_id}` | La elimina con sus mensajes. |  |
| `POST /conversations/{conversation_id}/messages` | Envía un mensaje. Responde al instante con `{user, assistant, run_id}`; el texto llega por el WebSocket (`chat.delta`). | `text`: texto ≤ 60000; `agent_id`: texto o null; `documents`: lista de texto; `voice`: sí/no |
| `POST /messages/{message_id}/regenerate` | Vuelve a responder al mismo mensaje. |  |
| `POST /chat/{run_id}/stop` | Detiene la respuesta en curso y conserva lo escrito. |  |
| `GET /conversations/{conversation_id}/export` | La conversación en Markdown. |  |

### Agentes

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /agents` | El equipo, con lo que hace cada uno ahora mismo y sus cifras. |  |
| `POST /agents` | Crea un agente propio. | `name`*: texto ≤ 40; `role`*: texto ≤ 80; `description`: texto ≤ 400; `instructions`*: texto ≤ 8000; `capabilities`: lista de texto; `tools`: lista de texto; `max_level`: entero 0–4; `max_steps`: entero 1–60; `profile`: objeto; `enabled`: sí/no |
| `GET /agents/{agent_id}` | Ficha completa: instrucciones, herramientas, historial y rendimiento. |  |
| `PATCH /agents/{agent_id}` | Cambia cualquier campo de un agente. | Cualquiera de: `name`: texto ≤ 40; `role`: texto ≤ 80; `description`: texto ≤ 400; `instructions`: texto ≤ 8000; `capabilities`: lista de texto; `tools`: lista de texto; `max_level`: entero 0–4; `max_steps`: entero 1–60; `profile`: objeto; `enabled`: sí/no |
| `DELETE /agents/{agent_id}` | Elimina un agente propio. Los siete de fábrica solo se pueden desactivar. |  |
| `POST /agents/{agent_id}/reset` | Devuelve un agente de fábrica a su configuración original. |  |
| `POST /agents/{agent_id}/assign` | Le encarga un trabajo suelto. Devuelve la misión de una tarea que se ha creado. | `task`*: texto ≤ 20000; `title`: texto ≤ 160; `deliverable`: texto ≤ 2000; `audit`: sí/no o null; `project_id`: texto o null; `documents`: lista de texto |
| `GET /tools` | Herramientas disponibles, con su nivel y sus parámetros. |  |

### Misiones

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /runs` | Misiones y encargos. `status=active` devuelve solo los abiertos. | `status`: texto o null; `project_id`: texto o null; `agent_id`: texto o null; `limit`: entero |
| `POST /runs` | Inicia una misión: JARVIS planifica, reparte, ejecuta, audita y presenta. | `goal`*: texto ≤ 20000; `title`: texto ≤ 160; `project_id`: texto o null; `documents`: lista de texto; `options`: objeto |
| `GET /runs/{run_id}` | Todo sobre una misión: plan, tareas, pasos, mensajes entre agentes, archivos y consumo. |  |
| `DELETE /runs/{run_id}` | Elimina una misión terminada. Si sigue abierta responde 409. |  |
| `POST /runs/{run_id}/pause` | La pausa guardando el punto exacto. |  |
| `POST /runs/{run_id}/resume` | La reanuda, también si falló o se quedó sin presupuesto. |  |
| `POST /runs/{run_id}/cancel` | La cancela. |  |
| `PUT /runs/{run_id}/plan` | Sustituye el plan mientras espera tu visto bueno. | `summary`*: texto ≤ 700; `success_criteria`*: lista de texto; `tasks`*: lista de objeto |
| `GET /approvals` | Autorizaciones. `status=all` incluye las ya resueltas. | `status`: texto; `limit`: entero |
| `POST /approvals/{approval_id}` | Responde a una autorización. `scope: run` la extiende al resto de la misión, si el permiso lo admite. | `approve`*: sí/no; `scope`: `once` · `run`; `note`: texto ≤ 500 |
| `GET /artifacts` | Archivos creados por los agentes. | `run_id`: texto o null; `project_id`: texto o null; `limit`: entero |
| `GET /artifacts/{artifact_id}` | Ficha del archivo y, si se puede leer como texto, su contenido. |  |
| `GET /artifacts/{artifact_id}/file` | El archivo. `download=true` fuerza la descarga. | `download`: sí/no |
| `POST /artifacts/{artifact_id}/reveal` | Lo muestra en el Finder. |  |
| `POST /artifacts/{artifact_id}/knowledge` | Guarda una copia en Conocimiento para poder consultarla y citarla. |  |

### Proyectos

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /projects` | Proyectos con su avance, estado de salud y fin previsto. | `archived`: sí/no |
| `POST /projects` | Crea un proyecto vacío. | `name`*: texto ≤ 120; `description`: texto ≤ 4000; `objectives`: lista de texto; `status`: `planning` · `active` · `paused` · `completed` · `archived`; `priority`: `low` · `medium` · `high` · `critical`; `start_date`: texto o null; `due_date`: texto o null; `agents`: lista de texto; `documentation`: texto ≤ 100000; `results`: texto ≤ 100000 |
| `POST /projects/propose` | De una frase a un plan con tareas y dependencias. No crea nada hasta que lo aceptas. | `instruction`*: texto ≤ 8000 |
| `POST /projects/from-plan` | Crea el proyecto a partir de un plan aceptado (y quizá corregido). | `plan`*: objeto; `due_date`: texto o null |
| `GET /projects/{project_id}` | Proyecto con sus tareas, salud, archivos, documentos y actividad. |  |
| `PATCH /projects/{project_id}` | Cambia cualquier campo. | Cualquiera de: `name`: texto ≤ 120; `description`: texto ≤ 4000; `objectives`: lista de texto; `status`: `planning` · `active` · `paused` · `completed` · `archived`; `priority`: `low` · `medium` · `high` · `critical`; `start_date`: texto o null; `due_date`: texto o null; `agents`: lista de texto; `documentation`: texto ≤ 100000; `results`: texto ≤ 100000 |
| `DELETE /projects/{project_id}` | Elimina el proyecto y sus tareas. |  |
| `GET /projects/{project_id}/timeline` | Calendario calculado: inicio y fin de cada tarea, camino crítico y retrasos. |  |
| `GET /projects/{project_id}/history` | Todo lo que ha cambiado, quién y cuándo. | `limit`: entero |
| `POST /projects/{project_id}/report` | Genera el informe del proyecto con sus datos reales. |  |
| `GET /tasks` | Tareas de todos los proyectos. | `project_id`: texto o null; `status`: texto o null; `agent_id`: texto o null; `open_only`: sí/no; `limit`: entero |
| `POST /projects/{project_id}/tasks` | Añade una tarea. | `title`*: texto ≤ 200; `description`: texto ≤ 8000; `status`: `backlog` · `todo` · `in_progress` · `review` · `blocked` · `done` · `cancelled`; `priority`: `low` · `medium` · `high` · `critical`; `parent_id`: texto o null; `agent_id`: texto o null; `start_date`: texto o null; `due_date`: texto o null; `estimate_hours`: número o null; `depends_on`: lista de texto; `result`: texto ≤ 100000 |
| `GET /tasks/{task_id}` | Tarea con sus subtareas, dependencias, encargos e historial. |  |
| `PATCH /tasks/{task_id}` | Cambia cualquier campo. Rechaza dependencias circulares. | Cualquiera de: `title`: texto ≤ 200; `description`: texto ≤ 8000; `status`: `backlog` · `todo` · `in_progress` · `review` · `blocked` · `done` · `cancelled`; `priority`: `low` · `medium` · `high` · `critical`; `parent_id`: texto o null; `agent_id`: texto o null; `start_date`: texto o null; `due_date`: texto o null; `estimate_hours`: número o null; `depends_on`: lista de texto; `result`: texto ≤ 100000 |
| `DELETE /tasks/{task_id}` | La elimina con sus subtareas. |  |
| `POST /tasks/{task_id}/run` | Encarga la tarea a un agente. Al terminar guarda el resultado: queda hecha, o «En revisión» si el auditor pone reservas. 409 si sus dependencias no están terminadas. | `agent_id`: texto o null; `notes`: texto ≤ 4000 |

### Automatizaciones

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /automations` | Automatizaciones con su próxima cita y última ejecución. |  |
| `POST /automations` | Crea una automatización, siempre desactivada. | `name`*: texto ≤ 120; `description`: texto ≤ 1000; `graph`: objeto; `project_id`: texto o null; `max_runs_per_hour`: entero 1–500 |
| `GET /automations/catalog` | Bloques, sucesos y biblioteca de flujos listos para usar. |  |
| `POST /automations/check` | Revisa un flujo sin guardarlo: `{problems, sensitive}`. | `graph`*: objeto |
| `POST /automations/draft` | Convierte una frase en un borrador de flujo. | `instruction`*: texto ≤ 4000 |
| `POST /automations/library/{template_id}` | Copia un flujo de la biblioteca. |  |
| `GET /automations/{automation_id}` | Automatización con su flujo e historial. |  |
| `PATCH /automations/{automation_id}` | Cambia cualquier campo. Modificar el flujo retira las autorizaciones previas. | Cualquiera de: `name`: texto ≤ 120; `description`: texto ≤ 1000; `graph`: objeto; `project_id`: texto o null; `max_runs_per_hour`: entero 1–500 |
| `DELETE /automations/{automation_id}` | La elimina con su historial. |  |
| `POST /automations/{automation_id}/enable` | La activa. `authorize` lista los bloques sensibles que autorizas de antemano. | `authorize`: lista de texto |
| `POST /automations/{automation_id}/disable` | La desactiva. |  |
| `POST /automations/{automation_id}/run` | La ejecuta ahora. `payload` simula los datos del disparador. | `payload`: objeto o null |
| `GET /automation-runs` | Historial de ejecuciones. | `automation_id`: texto o null; `limit`: entero |
| `GET /automation-runs/{run_id}` | Una ejecución bloque a bloque: entrada, salida, intentos y errores. |  |
| `POST /automation-runs/{run_id}/cancel` | La cancela. |  |
| `POST /automation-runs/{run_id}/retry` | Continúa desde el bloque que falló, sin repetir lo hecho. |  |

### Conocimiento

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /documents` | Documentos, carpetas, formatos admitidos y ruta de la bandeja de entrada. | `folder`: texto o null; `project_id`: texto o null; `text`: texto |
| `POST /documents` | Sube archivos (multipart). Cada uno se acepta o se rechaza por separado: `{documents, rejected}`. | `files`*: lista de archivos; `folder`: texto; `project_id`: texto; `conversation_id`: texto |
| `GET /documents/{document_id}` | Ficha y estado de lectura. |  |
| `PATCH /documents/{document_id}` | Cambia el título, la carpeta o el proyecto. | `title`: texto ≤ 200 o null; `folder`: texto ≤ 240 o null; `project_id`: texto o null |
| `DELETE /documents/{document_id}` | Lo elimina con su archivo, sus fragmentos y sus vectores. |  |
| `POST /documents/{document_id}/reindex` | Lo vuelve a leer. |  |
| `GET /documents/{document_id}/chunks` | Texto leído, por fragmentos. | `start`: entero; `limit`: entero |
| `GET /documents/{document_id}/file` | El archivo original. | `download`: sí/no |
| `POST /inbox/reveal` | Abre la bandeja de entrada en el Finder. |  |
| `GET /knowledge/search` | Búsqueda por palabras y significado. `semantic: false` indica que falta el modelo de búsqueda y solo se han usado palabras. | `q`: texto; `folder`: texto o null; `project_id`: texto o null; `limit`: entero |

### Memoria

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /memories` | Recuerdos y recuento por tipo y estado. | `type`: texto o null; `status`: texto o null; `project_id`: texto o null; `text`: texto; `limit`: entero |
| `POST /memories` | Guarda un recuerdo. Rechaza contraseñas, claves y tarjetas. | `content`*: texto ≤ 2000; `type`: `episodic` · `semantic` · `project` · `preference`; `subject`: texto ≤ 120; `importance`: entero 1–10; `project_id`: texto o null; `valid_until`: texto o null |
| `GET /memories/search` | Busca en la memoria. | `q`: texto; `project_id`: texto o null; `limit`: entero |
| `GET /memories/export` | Todo lo que JARVIS recuerda, en un archivo legible. |  |
| `POST /memories/forget` | Borra toda la memoria o un tipo. Exige `confirm: "OLVIDAR"`. | `type`: `episodic` · `semantic` · `project` · `preference` o null; `confirm`*: `OLVIDAR` |
| `GET /memories/{memory_id}` | Recuerdo con su origen, historial y versiones anteriores. |  |
| `PATCH /memories/{memory_id}` | Lo corrige. | `content`: texto ≤ 2000 o null; `type`: `episodic` · `semantic` · `project` · `preference` o null; `importance`: entero 1–10 o null; `project_id`: texto o null; `valid_until`: texto o null |
| `DELETE /memories/{memory_id}` | Lo borra para siempre. |  |
| `POST /memories/{memory_id}/confirm` | Da por bueno un recuerdo propuesto o por revisar. |  |
| `POST /memories/{memory_id}/restore` | Vuelve a dar por cierto un recuerdo sustituido o caducado |  |
| `POST /memories/{memory_id}/resolve` | Resuelve una contradicción: quedarse con el nuevo, el antiguo o ambos. | `keep`*: `new` · `old` · `both` |

### Ajustes

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /settings` | Todos los ajustes. |  |
| `PATCH /settings/{section}` | Cambia una sección. Los niveles 2 y 4 no admiten `auto`. | Los campos de esa sección, más abajo |
| `POST /integrations/web/test` | Consulta real a una fuente, para comprobar que funciona. | `source`*: texto |

### Modelos

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /models` | Modelos instalados, catálogo, descargas y quién usa cada uno. |  |
| `POST /models/download` | Descarga o continúa la descarga de un modelo del registro de Ollama. | `name`*: texto ≤ 160 |
| `POST /models/download/cancel` | Para la descarga. Lo descargado se conserva. | `name`*: texto ≤ 160 |
| `POST /models/unload` | Libera la memoria que ocupa. Se volverá a cargar cuando haga falta. | `name`*: texto ≤ 160 |
| `POST /models/test` | Prueba una configuración: devuelve la respuesta y la velocidad. | `profile`: objeto; `prompt`: texto ≤ 2000 |

### Voz

| Ruta | Qué hace | Parámetros o cuerpo |
|---|---|---|
| `GET /voice/status` | Qué hay disponible: voz, transcripción y permiso de micrófono. |  |
| `GET /voice/voices` | Voces en español instaladas en el Mac. |  |
| `POST /voice/transcribe` | Transcribe un audio (cuerpo binario). 403 si no has autorizado el micrófono en Ajustes. | `conversation_id`: texto o null |
| `POST /voice/speak` | Devuelve el texto hablado en WAV. | `text`*: texto ≤ 20000; `voice`: texto o null; `rate`: entero 90–360 o null; `conversation_id`: texto o null |
| `POST /voice/interrupt` | Calla la lectura en curso. |  |
| `GET /voice/history` | Historial de voz. Los audios no se guardan, solo el texto. | `limit`: entero |
| `DELETE /voice/history` | Borra el historial de voz. |  |

## Ajustes

Secciones de `PATCH /api/settings/{section}`.

| Sección | Campos |
|---|---|
| `general` | `user_name`: texto ≤ 60; `reply_style`: `conciso` · `equilibrado` · `detallado`; `notify_desktop`: sí/no |
| `models` | `default`: objeto; `roles`: objeto; `fallback_model`: texto; `embedding_model`: texto; `keep_alive_minutes`: entero 0–240; `request_timeout_s`: entero 20–1800 |
| `memory` | `enabled`: sí/no; `auto_extract`: sí/no; `min_importance`: entero 1–10; `confirm_personal`: sí/no; `max_injected`: entero 0–30 |
| `permissions` | `levels`: objeto; `tools`: objeto; `read_folders`: lista de texto; `approval_hours`: entero 1–168 |
| `integrations` | `web`: sí/no; `web_sources`: lista de `wikipedia` · `arxiv` · `github` · `stackexchange` · `hackernews`; `searxng_url`: texto; `external_models`: sí/no; `external_daily_tokens`: entero |
| `voice` | `microphone`: sí/no; `voice`: texto; `rate`: entero 90–360; `language`: texto; `speak_replies`: sí/no |
| `autonomy` | `review_plan`: sí/no; `audit_tasks`: sí/no; `max_parallel`: entero 1–4; `max_attempts`: entero 1–4; `max_minutes`: entero 1–480; `max_llm_calls`: entero 4–1000; `max_tool_calls`: entero 4–2000; `max_tokens`: entero 5000–10000000; `resume_on_start`: sí/no; `keep_awake`: sí/no |
| `dashboard` | `panels`: lista de objeto |
