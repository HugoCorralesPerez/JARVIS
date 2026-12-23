# Automatizaciones

«Cuando ocurra X, haz Y». Se crean en Automation, de tres maneras: partiendo de un flujo de la biblioteca, describiéndolo con una frase, o desde cero en el constructor visual.

## Primeros pasos

1. Entra en **Automation** y elige un flujo de la biblioteca, o pulsa **Nuevo flujo**.
2. En el constructor, añade bloques y une la salida de uno con la entrada del siguiente. Pulsa un bloque para configurarlo. Si algo falta, el propio bloque lo dice y no se puede activar.
3. **Ejecutar ahora** lo prueba con datos de ejemplo.
4. **Activar** lo pone en marcha. Si contiene acciones sensibles, te pregunta cuáles autorizas de antemano.

Un flujo nuevo nace siempre desactivado.

## Biblioteca

| Flujo | Qué hace |
|---|---|
| Resumen de cada mañana | A las 9:00, el Gestor revisa tus proyectos y te avisa de lo urgente |
| Analizar documentos nuevos | Al añadir un documento, el Investigador lo resume y extrae fechas, cifras y tareas |
| Encadenar dos agentes | Cuando el Investigador termina, el Estratega convierte sus hallazgos en un plan |
| Avisar si algo falla | Si una misión o un agente no puede terminar, te llega el motivo |
| Informe al completar un proyecto | Al cerrar un proyecto se genera y guarda su informe |
| Archivar facturas con visto bueno | Si llega una factura a la bandeja de entrada, propone la tarea de pagarla y espera tu respuesta |

## Bloques

**Disparadores.** Un flujo puede tener varios.

| Bloque | Empieza cuando… |
|---|---|
| Inicio manual | Pulsas Ejecutar |
| Horario | Llega la hora: cada día, ciertos días de la semana, cada mes, o una expresión cron propia |
| Documento añadido | Un documento nuevo está leído. Puede limitarse a una carpeta o a la bandeja de entrada |
| Suceso | Ocurre algo dentro de JARVIS, con filtros opcionales |

Sucesos disponibles: un documento está listo o no se pudo leer; un agente o misión termina, falla o queda en pausa; una tarea se completa o se desbloquea; se crea o se completa un proyecto; se pide una autorización; aparece una contradicción en la memoria; falla una herramienta, otra automatización o una respuesta del chat.

**Lógica.**

| Bloque | Hace |
|---|---|
| Condición | Compara un valor y sigue por «sí» o por «no»: igual, distinto, contiene, no contiene, mayor, menor, existe, o un patrón con `*` y `?` |
| Espera | Aguarda de un segundo a un día |
| Tu visto bueno | Pregunta y sigue por «aprobado» o «rechazado» |

**Acciones.** Todas admiten reintentos, y qué hacer si fallan: detener el flujo, continuar, o seguir por la salida de error.

| Bloque | Hace |
|---|---|
| Encargo a un agente | Un trabajo para uno del equipo, con auditoría opcional |
| Misión | Un objetivo que planifica y reparte JARVIS |
| Preguntar al modelo | Redactar, resumir o clasificar un texto, sin herramientas |
| Herramienta | Una herramienta concreta con sus parámetros |
| Aviso | Una notificación |
| Crear tarea | Una tarea en un proyecto, con plazo en días |
| Informe de proyecto | El informe con los datos reales |

## Usar datos de bloques anteriores

Escribe entre llaves dobles, o elige el dato con el botón de variables:

| Variable | Contiene |
|---|---|
| `{{trigger.document.title}}` | El título del documento que disparó el flujo |
| `{{trigger.run.result}}` | El resultado de la misión que acaba de terminar |
| `{{nodes.n2.text}}` | El texto que produjo el bloque `n2` |
| `{{now.date}}` | La fecha de hoy |

Solo sustituyen texto: no se ejecuta nada de lo que contengan.

## Permisos

Son los mismos que en el resto de JARVIS ([SECURITY.md](SECURITY.md)). Al activar un flujo con una acción sensible puedes autorizarla de antemano, pero solo si es **fija**: el mismo comando, la misma dirección. Si contiene variables, cada ejecución te pregunta, porque lo que se haría depende de datos que aún no existen. Las acciones externas (nivel 4) preguntan siempre. Si cambias el flujo, las autorizaciones se retiran y se vuelve a preguntar.

## Protecciones

- **Bucles.** Un flujo no puede dispararse a sí mismo, ni a través de otros. Las cadenas tienen un máximo de cinco eslabones.
- **Frecuencia.** Veinte ejecuciones por hora como máximo; se cambia en cada flujo.
- **Reintentos** con pausa entre intentos, hasta cinco.
- **Si el Mac estaba dormido**, una cita perdida hace menos de dos horas se ejecuta al despertar. Si hace más, se registra como perdida y no se ejecuta a deshora.
- **Si JARVIS se cierra a medias**, al volver continúa desde el último bloque terminado.

JARVIS tiene que estar en marcha para que se cumplan los horarios. Para que arranque solo al iniciar sesión, mira [INSTALLATION.md](INSTALLATION.md#arrancar-al-iniciar-sesión).

## Historial

Cada ejecución guarda qué recibió y qué produjo cada bloque, cuántos intentos hizo y por qué falló. **Reintentar** continúa desde el bloque que falló, sin repetir lo que ya se hizo. Una ejecución que espera tu autorización la muestra ahí mismo.

## Dónde está en el código

`automations/graph.py` (bloques, comprobaciones, variables), `engine.py` (ejecución) y `library.py`. Pruebas: `tests/test_automations.py` y `frontend/e2e/automatizaciones.spec.ts`.
