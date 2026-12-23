<!-- Generado por scripts/gen_docs.py. No lo edites a mano: cambia el código y vuelve a generarlo. -->

# Herramientas

Lo único que un agente puede hacer es usar estas herramientas. Cada una valida sus parámetros, comprueba el permiso, tiene un tiempo máximo y deja registro. El nivel decide si se ejecuta sola o te pregunta ([SECURITY.md](SECURITY.md)); para añadir una nueva, mira [ARCHITECTURE.md](ARCHITECTURE.md#ampliar-jarvis).

## Nivel 0: consultar

| Herramienta | Qué hace | Parámetros | La usan |
|---|---|---|---|
| **Analizar datos** `data_profile` | Describe un conjunto de datos: tablas, columnas, tipos, rangos, vacíos y una muestra. Úsala siempre antes de consultar. | `path`*: texto | Analista, Auditor |
| **Consultar datos** `data_query` | Ejecuta una consulta SQL de solo lectura sobre CSV, Excel, JSON, Parquet o SQLite. Calcula aquí todas las cifras: no las estimes. | `path`*: texto; `sql`*: texto | Analista, Auditor |
| **Listar archivos** `files_list` | Lista los archivos de una carpeta del espacio de trabajo. | `path`: texto | JARVIS, Investigador, Programador, Analista, Estratega, Gestor, Auditor |
| **Leer archivo** `files_read` | Lee un archivo de texto, código, PDF, Word, Excel o PowerPoint. | `path`*: texto; `start_line`: entero; `max_lines`: entero 1–2000 | JARVIS, Investigador, Programador, Analista, Estratega, Gestor, Auditor |
| **Buscar en archivos** `files_search` | Busca un texto exacto en los archivos de trabajo (código, datos). No busca en los documentos del usuario. | `text`*: texto; `path`: texto; `pattern`: texto | Investigador, Programador, Auditor |
| **Leer documento** `knowledge_read` | Lee por orden los fragmentos de un documento de la base de conocimiento. | `document`*: texto; `start`: entero | JARVIS, Investigador, Auditor |
| **Buscar en documentos** `knowledge_search` | Busca por significado en los documentos del usuario (contratos, manuales, apuntes…) y devuelve fragmentos numerados. | `query`*: texto; `document`: texto | JARVIS, Investigador, Estratega, Auditor |
| **Consultar la memoria** `memory_search` | Busca en lo que sabes del usuario, sus preferencias, decisiones y proyectos. | `query`*: texto | JARVIS, Investigador, Estratega |
| **Ver un proyecto** `project_details` | Detalle de un proyecto: objetivos, problemas y tareas con sus identificadores. | `project`*: texto | JARVIS, Estratega, Gestor |
| **Ver proyectos** `projects_overview` | Resumen de todos los proyectos con su avance, retrasos y fin previsto. | — | JARVIS, Estratega, Gestor |
| **Ver recordatorios** `reminders_list` | Recordatorios y avisos pendientes, con su día y su hora. | — | JARVIS |
| **Ver tareas pendientes** `tasks_pending` | Tareas abiertas de todos los proyectos, primero las vencidas. | — | JARVIS, Gestor |

## Nivel 1: crear en el espacio de trabajo

| Herramienta | Qué hace | Parámetros | La usan |
|---|---|---|---|
| **Crear gráfico** `data_chart` | Dibuja un gráfico SVG a partir de una consulta SQL. Sube al nivel 2 si el archivo ya existe. | `path`*: texto; `sql`*: texto; `kind`*: `bar` · `line` · `scatter` · `histogram`; `title`*: texto ≤ 120; `output`*: texto; `unit`: texto ≤ 40 | Analista |
| **Encargar a un especialista** `delegate` | Encarga una tarea concreta a otro agente y espera su resultado. | `agent`*: texto; `task`*: texto | JARVIS |
| **Crear documento** `document_create` | Crea un documento o informe (.md, .docx o .html) a partir de Markdown. Las imágenes se insertan con `![texto](archivo.svg)`. Sube al nivel 2 si el archivo ya existe. | `path`*: texto; `title`*: texto ≤ 160; `markdown`*: texto | Investigador, Programador, Analista, Estratega |
| **Escribir archivo** `files_write` | Crea un archivo de texto o código con el contenido completo indicado. Sube al nivel 2 si el archivo ya existe. | `path`*: texto; `content`*: texto | Programador |
| **Guardar en la memoria** `memory_save` | Guarda algo duradero que el usuario ha dicho o decidido. Nunca contraseñas ni datos bancarios. | `content`*: texto ≤ 500; `type`*: `preference` · `semantic` · `project` · `episodic`; `subject`*: texto ≤ 80 | JARVIS |
| **Iniciar misión autónoma** `mission_start` | Lanza un trabajo largo de varios pasos (planificar, ejecutar, revisar) en segundo plano. Úsala para objetivos complejos, no para preguntas. | `goal`*: texto | JARVIS |
| **Crear proyecto** `project_create` | Crea un proyecto vacío. Para uno con tareas ya planificadas usa project_plan. | `name`*: texto ≤ 120; `description`: texto ≤ 2000; `objectives`: lista de texto; `due_date`: texto o null | Gestor |
| **Planificar proyecto** `project_plan` | Convierte un objetivo en un proyecto con tareas, dependencias y estimaciones. | `instruction`*: texto; `due_date`: texto o null | JARVIS, Estratega |
| **Informe de proyecto** `project_report` | Genera el informe de un proyecto con sus datos reales y lo guarda. | `project`*: texto | JARVIS, Gestor |
| **Crear recordatorio** `reminder_create` | Programa un aviso para el usuario en un día y una hora, una vez o repetido. | `text`*: texto ≤ 160; `date`: texto; `time`: texto; `in_minutes`: entero 1–525600 o null; `repeat`: `no` · `daily` · `weekdays` · `weekly` · `monthly` · `yearly`; `every_hours`: `1` · `2` · `3` · `4` · `6` · `8` · `12` o null; `every_minutes`: `5` · `10` · `15` · `20` · `30` o null; `until`: texto | JARVIS |
| **Crear tarea** `task_create` | Añade una tarea a un proyecto. | `project`*: texto; `title`*: texto ≤ 200; `description`: texto ≤ 4000; `priority`: `low` · `medium` · `high` · `critical`; `due_date`: texto o null; `estimate_hours`: número o null; `agent`: texto | JARVIS, Estratega, Gestor |
| **Actualizar tarea** `task_update` | Cambia el estado, la prioridad, la fecha o el resultado de una tarea. | `task_id`*: texto; `status`: `backlog` · `todo` · `in_progress` · `review` · `blocked` · `done` · `cancelled` o null; `priority`: `low` · `medium` · `high` · `critical` o null; `due_date`: texto o null; `result`: texto o null | JARVIS, Gestor |

## Nivel 2: modificar con autorización

| Herramienta | Qué hace | Parámetros | La usan |
|---|---|---|---|
| **Mover a la papelera** `files_delete` | Mueve un archivo o carpeta a la papelera del espacio de trabajo. | `path`*: texto | Programador |
| **Modificar archivo** `files_edit` | Sustituye un fragmento exacto de un archivo existente por otro texto. Sube al nivel 2 si el archivo ya existe. | `path`*: texto; `find`*: texto; `replace`*: texto | Programador |
| **Olvidar** `memory_forget` | Elimina para siempre un recuerdo. Busca antes su id con memory_search. | `memory_id`*: entero | JARVIS |
| **Quitar recordatorio** `reminder_cancel` | Elimina un recordatorio pendiente. | `reminder`*: texto | JARVIS |

## Nivel 3: ejecutar procesos controlados

| Herramienta | Qué hace | Parámetros | La usan |
|---|---|---|---|
| **Ejecutar código Python** `code_run` | Ejecuta un programa de Python en un entorno aislado sin red y devuelve su salida. | `code`*: texto; `timeout_s`: entero 5–300 | Programador, Analista |
| **Ejecutar script** `script_run` | Ejecuta un script .py o .js que ya existe en el espacio de trabajo. | `path`*: texto; `args`: lista de texto; `timeout_s`: entero 5–300 | Programador |
| **Ejecutar comando** `shell_run` | Ejecuta un comando de la lista permitida en el entorno aislado. | `command`*: texto ≤ 1000 | Programador |
| **Ejecutar pruebas** `tests_run` | Ejecuta las pruebas automáticas (pytest o node --test) del espacio de trabajo. Si hay una web hecha con http.server, comprueba que contesta. | `path`: texto | Programador, Auditor |

## Nivel 4: acción externa

| Herramienta | Qué hace | Parámetros | La usan |
|---|---|---|---|
| **Leer página web** `web_read` | Descarga una página y devuelve su texto principal. Requiere activar la integración web. | `url`*: texto ≤ 2000; `start`: entero | Investigador |
| **Buscar en internet** `web_search` | Busca en fuentes públicas y devuelve títulos, direcciones y extractos numerados para citar. Requiere activar la integración web. | `query`*: texto ≤ 300; `source`*: `wikipedia` · `arxiv` · `github` · `stackexchange` · `hackernews` · `searxng`; `limit`: entero 1–15 | Investigador |
