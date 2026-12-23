# Pruebas

```bash
./jarvis test
```

Tarda unos 12 segundos: los grupos corren en paralelo y cada prueba monta su propio JARVIS con una base de datos temporal. **Ninguna toca tus datos.**

| Orden | Añade |
|---|---|
| `./jarvis test --interfaz` | La interfaz completa en Google Chrome (menos de un minuto) |
| `./jarvis test --real` | Los modelos de verdad (varios minutos; necesita el modelo descargado) |

## Qué se comprueba

| Grupo | Archivo | Escenarios |
|---|---|---|
| Permisos | `test_permissions.py` | Los niveles 2 y 4 no se pueden automatizar; el permiso vale solo para la acción exacta mostrada; caduca; se niega con motivo; un agente no pasa de su techo |
| Aislamiento | `test_sandbox.py` | Un programa no puede leer tu carpeta personal, salir a la red, escribir fuera, lanzar otros programas ni agotar la memoria. Avisa de bibliotecas que no están y de páginas con el JavaScript roto. Cada ronda de pruebas empieza de cero y pide las páginas de la web |
| Memoria | `test_memory.py` | Qué se guarda y qué no, secretos, contradicciones, versiones, caducidad, olvido real, modo privado |
| Conocimiento | `test_knowledge.py` | Todos los formatos, búsqueda, citas, carpetas, bandeja de entrada, archivos dañados y manipulados |
| Misiones | `test_missions.py` | Dependencias, correcciones del auditor, cambio de agente, entregas que faltan o no arrancan, límites, pausa, cancelación y **continuar tras un apagón** |
| Chat | `test_chat.py` | Herramientas, contexto, resumen de conversaciones largas, errores del modelo |
| Automatizaciones | `test_automations.py` | Horarios, sucesos, condiciones, reintentos, bucles, permisos previos, continuar tras un fallo |
| Recordatorios | `test_reminders.py` | Más de doscientas formas de decir cuándo, lo que falta por decir, repeticiones con final, cambios de hora, avisos atrasados y un modelo que copia mal la fecha |
| Proyectos | `test_projects.py` | Dependencias circulares, camino crítico, retrasos, informes |
| Herramientas | `test_tools.py` | Cada una, con datos reales y con entradas hostiles |
| Modelos | `test_llm.py` | Reintentos, formatos no válidos, respuestas que no caben y se continúan, descargas que se cortan, límite de gasto externo |
| Voz | `test_voice.py` | Consentimiento, audios dañados, lectura |
| API | `test_api.py` | Sesión, peticiones de otras webs, errores, persistencia al reiniciar |
| Comando | `test_launcher.py` | Arrancar, parar con una pestaña abierta, copiar y recuperar |
| Documentación | `test_docs.py` | La referencia coincide con el código y los enlaces existen |
| Interfaz, piezas | `frontend/src/tests/` | Fechas, horarios, flujos, gráficos, textos, conexión en directo |
| Interfaz, completa | `frontend/e2e/` | Un navegador de verdad hace lo que harías tú: conversar, autorizar, crear un proyecto, construir un flujo, matar el servidor a mitad de una misión… |
| Modelos reales | `test_real.py` | Buscar por significado, detectar contradicciones, citar, crear un recordatorio en su fecha, preguntar la hora si falta, ignorar órdenes ocultas y completar una misión cuyas cifras comprueba la propia prueba |

## Cómo están hechas

**Un modelo de mentira donde el modelo no es lo que se prueba.** `tests/conftest.py` tiene un modelo con guion: cada prueba decide qué contesta, incluidas respuestas malas. Todo lo demás es real: base de datos, recinto aislado, archivos, permisos. Así se prueba qué hace JARVIS cuando el modelo se equivoca, y siempre da el mismo resultado.

**La interfaz, contra un JARVIS entero.** `tests/demo.py` arranca el servidor de verdad con un Ollama simulado. Sirve también para trabajar en la interfaz sin modelos:

```bash
backend/.venv/bin/python tests/demo.py --port 8431
```

Usa datos temporales de ejemplo, que se borran al cerrarlo. Con `--vacio` empieza sin nada y con `--sin-modelos` simula una instalación a medias.

**Cualquier error en la consola del navegador hace fallar la prueba**, aunque la pantalla parezca correcta.

**También con el motor de Safari.** No viene con el Mac en una versión que se pueda automatizar, así que la primera orden baja una de pruebas (unos 100 MB, gratis) a `.runtime/browsers/`:

```bash
scripts/ui.sh safari
```

```bash
JARVIS_BROWSER=webkit scripts/ui.sh e2e
```

## Comparar modelos

```bash
backend/.venv/bin/python scripts/bench_models.py qwen3.5:4b-q4_K_M qwen3.5:9b-q4_K_M
```

Hace a cada modelo los encargos reales de JARVIS (elegir herramienta, planificar, auditar, recordar, citar, no dejarse manipular) y comprueba la respuesta sin opinar. Cierra JARVIS antes: si comparten la GPU, las velocidades no valen. Los resultados de este Mac están en [AGENTS.md](AGENTS.md#modelos).

## Al cambiar algo

```bash
backend/.venv/bin/pytest tests/test_memory.py -k contradi
```

```bash
scripts/ui.sh e2e proyectos
```

- Estilo y tipos: `backend/.venv/bin/ruff check backend/jarvis --config backend/pyproject.toml` y `(cd backend && .venv/bin/mypy jarvis --config-file pyproject.toml)`; en la interfaz, `scripts/ui.sh typecheck`.
- Si falla una prueba de interfaz, la captura y la grabación quedan en `.runtime/e2e/`.
