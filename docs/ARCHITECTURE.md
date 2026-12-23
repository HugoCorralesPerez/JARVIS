# Arquitectura

JARVIS es un único programa que corre en tu Mac: un servidor en Python que también entrega la interfaz web. Todo lo que sabe está en una base de datos SQLite dentro de `data/`, y los modelos de lenguaje los ejecuta un Ollama propio, dentro de `.runtime/`. No hay nube, cuentas ni servicios contratados.

```mermaid
flowchart TB
  UI["Interfaz (React)<br/>8 secciones"] -- "HTTP + WebSocket<br/>solo 127.0.0.1" --> API["API y vigilante de acceso"]
  API --> CHAT["Chat"] & MIS["Misiones"] & AUT["Automatizaciones"] & PRO["Proyectos"] & CON["Conocimiento"] & MEM["Memoria"]
  CHAT & MIS & AUT --> RUN["Bucle de agente"]
  RUN --> EXE["Ejecutor de herramientas"]
  EXE --> POL{"Permisos"} -- "te pregunta" --> UI
  EXE --> BOX["Recinto aislado<br/>(Python, Node, pruebas)"]
  EXE --> MEM & CON & PRO
  RUN & MIS & MEM --> GATE["Puerta de modelos"] --> OLL["Ollama del proyecto"]
  MEM & CON & PRO & MIS & AUT & CHAT --> DB[("SQLite<br/>+ texto + vectores")]
  BUS(["Bus de sucesos"]) --> UI & AUT & DB
```

## Componentes

| Carpeta (`backend/jarvis/`) | Responsabilidad |
|---|---|
| `core/` | Base de datos y migraciones, ajustes, bus de sucesos, ocultación de secretos, búsqueda, vectores, fechas dichas en español, registros y métricas |
| `llm/` | Puerta única a los modelos: elige modelo por papel, reparte la GPU, reintenta, mide. Conectores de Ollama y de cualquier API compatible con OpenAI. Descargas que se reanudan |
| `tools/` | Catálogo de herramientas, permisos, autorizaciones ligadas a la acción exacta, espacio de trabajo y recinto aislado |
| `agents/` | Definición del equipo, bucle de razonamiento y herramientas, límites, pausa y cancelación |
| `orchestrator/` | Misiones: planificar, repartir, ejecutar, comprobar, auditar, corregir y presentar |
| `chat/` | Conversaciones, contexto que lee el modelo en cada turno, adjuntos y resúmenes |
| `memory/` | Qué se recuerda, contradicciones, caducidad y olvido ([MEMORY_SYSTEM.md](MEMORY_SYSTEM.md)) |
| `knowledge/` | Importar documentos, trocearlos, indexarlos y buscarlos con cita |
| `projects/` | Proyectos, tareas, dependencias, calendario calculado e informes |
| `automations/` | Flujos: disparadores, condiciones, acciones, reintentos e historial ([AUTOMATIONS.md](AUTOMATIONS.md)) |
| `voice/` | Transcripción y lectura en voz alta |
| `api/` | Rutas, vigilante de acceso y WebSocket ([API.md](API.md)) |
| `bootstrap.py` | Monta los servicios en orden; encendido, apagado y tareas periódicas |

La interfaz está en `frontend/src/`: `app/` (marco, búsqueda, autorizaciones), `features/` (una pantalla por archivo), `ui/` (piezas y gráficos propios), `lib/` (datos, sucesos, formato) y `styles/`.

## Cómo viaja una petición

**Una pregunta en el chat.** La API guarda el mensaje y responde al instante. El servicio de chat reúne el contexto: instrucciones, conversación reciente, recuerdos pertinentes y pistas sobre tus documentos. El modelo responde o pide una herramienta; el ejecutor la valida, comprueba el permiso y la ejecuta; el resultado vuelve al modelo. El texto llega a la pantalla por el WebSocket según se escribe. Al terminar, otra llamada en segundo plano decide si has dicho algo que merezca recordarse.

**Una misión.** JARVIS pide un plan con forma fija (tareas, agente, resultado comprobable, dependencias) y, si así lo tienes configurado, espera tu visto bueno. Cada tarea la hace su agente en un espacio de trabajo común. Después van dos controles: primero hechos que comprueba el programa (¿existe el archivo?, ¿es válido?, ¿pasan las pruebas?) y luego la opinión del auditor. Si algo falla, vuelve al agente con correcciones concretas. Si sigue fallando, el coordinador decide una vez: reintentar con otro encargo, cambiar de agente, seguir sin esa tarea o parar. Al final redacta el resultado y se audita entero. Detalles en [AGENTS.md](AGENTS.md).

**Una automatización.** El bus de sucesos o el reloj despiertan un flujo. Cada bloque guarda su entrada y su salida, así que tras un fallo o un apagón continúa donde estaba.

**Pausar, apagar y fallar son lo mismo.** Un agente guarda su estado en disco después de cada paso. Pausar es parar ahí; reanudar es leer ese estado. Por eso una misión sobrevive a que cierres JARVIS de golpe (hay una prueba que lo hace).

## Datos

Un solo archivo, `data/jarvis.db`, con copias diarias. El esquema está en `core/migrations/`; antes de cada migración se hace una copia.

| Tablas | Qué guardan |
|---|---|
| `conversations`, `messages` | Conversaciones; cada respuesta incluye fuentes, pasos y archivos |
| `runs`, `run_tasks`, `run_steps`, `agent_messages` | Misiones, sus tareas con el estado para reanudarlas, cada paso y lo que se dicen los agentes |
| `tool_calls`, `approvals`, `grants` | Cada uso de una herramienta, cada autorización y su alcance |
| `artifacts` | Archivos creados, con su autor y su misión |
| `memories`, `memory_history` | Recuerdos, su origen y sus versiones |
| `documents`, `chunks` | Documentos y sus fragmentos |
| `projects`, `tasks`, `task_dependencies` | Proyectos |
| `automations`, `automation_runs`, `automation_node_runs` | Flujos y su historial bloque a bloque |
| `agents`, `settings` | Equipo y ajustes |
| `events`, `model_calls`, `notifications`, `voice_interactions` | Actividad (120 días), consumo de modelos (180 días), avisos y voz |
| `*_fts`, `vec_*` | Índices de texto (FTS5) y de significado (sqlite-vec) |

Fuera de la base de datos: `data/documents/` (originales), `data/workspaces/` (archivos de los agentes), `data/inbox/` (bandeja de entrada), `data/logs/` y `data/session.key`.

## Decisiones

Cada una se tomó comparando alternativas en diciembre de 2026.

| Necesidad | Elegido | Alternativas | Por qué |
|---|---|---|---|
| Coordinar agentes | Orquestador propio sobre SQLite | LangGraph, CrewAI, AutoGen, Temporal | Hacían falta permisos por acción, pausa real y continuar tras un apagón. Los puntos de control de esos marcos guardan estado, pero no garantizan la ejecución duradera ([Diagrid](https://www.diagrid.io/blog/checkpoints-are-not-durable-execution-why-langgraph-crewai-google-adk-and-others-fall-short-for-production-agent-workflows)). Temporal exige un servidor aparte. Son unas 2.200 líneas que se pueden leer enteras |
| Base de datos | SQLite | PostgreSQL | Un usuario, un Mac: sin servidor, una copia es un archivo |
| Vectores | sqlite-vec | ChromaDB, Qdrant, LanceDB | En la misma base y la misma transacción que el texto: borrar un documento borra sus vectores. Recorre todo sin índice, y a escala personal (decenas de miles de fragmentos) tarda milisegundos ([comparativa](https://www.actian.com/blog/developer/comparing-embedded-vector-databases/)) |
| Búsqueda | Palabras + significado, fusionadas | Solo vectores | Los nombres propios, códigos y fechas se encuentran por palabras; las preguntas, por significado |
| Modelos | Ollama aislado en el proyecto | LM Studio, llama.cpp, MLX directo, vLLM | Código abierto, herramientas y formatos forzados por esquema, un proceso que JARVIS arranca y para. La puerta de modelos permite cambiarlo |
| Ejecutar código | `sandbox-exec` de macOS | Docker, máquinas virtuales | Aísla archivos y red sin instalar nada ni reservar memoria. Es el mecanismo que usan Codex y Claude Code en Mac ([análisis](https://simonwillison.net/2025/Nov/9/codex-sandbox-investigation/)). Docker reservaría varios de los 16 GB que necesitan los modelos |
| Memoria | Propia, con reglas explícitas | Mem0, Zep, Letta | Qué guarda, por qué y qué hace ante una contradicción tiene que poder verse y corregirse. Esos sistemas necesitan más llamadas al modelo por mensaje ([comparativa](https://atlan.com/know/best-ai-agent-memory-frameworks-2026/)) |
| Automatizaciones | Motor propio | n8n, Node-RED | Comparten permisos, agentes, autorizaciones e historial con el resto; n8n sería otro servicio con otras credenciales |
| Datos tabulares | DuckDB | pandas | SQL de solo lectura sobre CSV, Excel y Parquet; el modelo escribe mejor SQL que código para esto |
| Interfaz | React + Vite, servida por el propio servidor | Next.js, Electron | No hace falta servidor de Node ni SEO. Electron añadiría 200 MB para la misma pantalla |
| Observabilidad | Tablas propias y pantalla Activity | Langfuse, OpenTelemetry | Todo queda en el Mac y se ve sin instalar nada |
| Navegar la web | API públicas oficiales, con permiso | Playwright, buscadores de pago | Gratis, estable y sin saltarse condiciones de uso. Un navegador automatizado con tu sesión es un riesgo que hoy no compensa |

### Modelos

El Mac tiene un chip M5 con 16 GB de memoria compartida entre el sistema, las aplicaciones y el modelo. Eso marca el techo: un modelo de unos 9.000 millones de parámetros comprimido a 4 bits (unos 6,5 GB en disco) cabe con holgura; uno de 27.000 o 35.000 millones, no. Qwen 3.5 es la familia recomendada para 16 GB en las comparativas consultadas ([1](https://hussain-nazary.github.io/local-ai-16gb-macbook.html), [2](https://llmcheck.net/blog/best-local-llm-16gb-mac/)).

Se usan las versiones `q4_K_M` y no las etiquetas por defecto de Ollama: en Mac estas apuntan a versiones MLX más pesadas ([explicación](https://modelfit.io/blog/ollama-0-40-0-mlx-default-apple-silicon/)). Qué modelo hace cada trabajo se decidió midiendo; los resultados están en [AGENTS.md](AGENTS.md#modelos).

## Dependencias

| Pieza | Para qué | Licencia |
|---|---|---|
| Python 3.13, FastAPI, Uvicorn, Pydantic, httpx | Servidor | PSF, MIT, BSD |
| SQLite, sqlite-vec | Datos y vectores | Dominio público, MIT/Apache |
| Ollama 0.40 | Motor de modelos | MIT |
| Qwen 3.5, EmbeddingGemma | Modelos | Apache 2.0, licencia Gemma |
| mlx-whisper, Whisper turbo, ffmpeg | Transcripción | MIT, LGPL |
| DuckDB, openpyxl, python-docx, python-pptx, PDFium, Beautiful Soup | Datos y documentos | MIT, BSD, Apache |
| React, Vite, React Flow, TanStack Query, Zustand, Motion | Interfaz | MIT |

Las versiones exactas están fijadas en `backend/uv.lock` y `frontend/package-lock.json`. El instalador comprueba la huella de Ollama antes de usarlo.

## Riesgos técnicos

| Riesgo | Qué se ha hecho |
|---|---|
| Un modelo pequeño se equivoca | Formatos forzados por esquema, comprobaciones que no dependen del modelo, auditor, y tú apruebas lo que importa. Aun así puede fallar: revisa los resultados |
| Texto malicioso dentro de un documento o una web | Se marca como datos, no puede conceder permisos ni crear recuerdos sin confirmar, y las acciones sensibles te preguntan mostrando lo que harán de verdad |
| Apple declara obsoleto `sandbox-exec` | Sigue funcionando en macOS 26 y lo usan otras herramientas importantes. Si desapareciera, JARVIS deja de ejecutar código en vez de ejecutarlo sin aislar. El sustituto sería una máquina virtual ligera |
| Falta de memoria | Un solo modelo grande a la vez, contexto limitado, se descarga tras 10 minutos sin uso |
| Se corrompe la base de datos | WAL, comprobación de integridad en `./jarvis doctor`, copia diaria y copia antes de migrar |

## Costes

Ninguno: todo es gratuito y local. Lo que consume es disco (unos 13 GB con los modelos), batería y memoria mientras trabaja. Los modelos externos existen como conector apagado; activarlos exige escribir una clave en `.env` **y** encenderlos en Settings → Integraciones, con un máximo diario de tokens.

## Ampliar JARVIS

**Una herramienta.** Una función asíncrona, un modelo Pydantic con sus parámetros y un nivel. Añádela a `TOOLS` en un módulo de `tools/builtin/`:

```python
class WordsArgs(BaseModel):
    path: str = Field(description="Archivo de texto del espacio de trabajo")

async def words_count(ctx: ToolContext, args: WordsArgs) -> ToolResult:
    text = ctx.workspace.resolve(args.path).read_text()   # rechaza rutas fuera del espacio de trabajo
    return ToolResult(f"{len(text.split())} palabras")

TOOLS = [..., Tool("words_count", "Contar palabras", "Cuenta las palabras de un archivo.", 0, WordsArgs, words_count, "archivos")]
```

Ya valida, registra, respeta permisos y aparece en la interfaz y en `/api/tools`. Si el nivel es 2 o superior, define `preview` para que la autorización muestre qué va a pasar. Asígnala a un agente desde Agents, o en `agents/registry.py`.

**Un agente.** Desde la interfaz (Agents → Crear agente), o con un `Blueprint` nuevo en `agents/registry.py` si debe venir de fábrica.

**Un bloque de automatización.** Un modelo en `automations/graph.py` (y su nombre en `NODES` y `NAMES`), su ejecución en `engine.py` y su formulario en `frontend/src/features/flow-blocks.tsx`.

**Un suceso que dispare flujos.** Emítelo con `bus.emit("cosa.ocurrida", …)` y añádelo a `EVENTS` en `automations/graph.py`.

**Un formato de documento.** Un lector en `knowledge/parsers.py` y su extensión en `SUPPORTED`. Los lectores corren en un proceso sin red ni permiso de escritura.

**Otro proveedor de modelos.** Implementa `Provider` (`llm/base.py`): `complete`, `embed`, `models` y `health`. Regístralo en `bootstrap.py`.

**Un cambio en los datos.** Un archivo nuevo en `core/migrations/` (`002_lo_que_sea.sql`). Se aplica solo al arrancar, con copia previa.

**Una pantalla.** Un archivo en `frontend/src/features/`, su ruta en `main.tsx` y su entrada en `app/shell.tsx`. Pide datos con `useApi('/ruta')`: se refrescan solos cuando llega un suceso relacionado (`lib/live.ts`).

Después de tocar rutas o herramientas, `backend/.venv/bin/python scripts/gen_docs.py` actualiza la referencia. Una prueba avisa si se te olvida.
