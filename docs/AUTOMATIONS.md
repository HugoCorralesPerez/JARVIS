# Automatizaciones

«Cuando ocurra X, haz Y». Se crean en Automation, de tres maneras: partiendo de una plantilla, describiéndolas con una frase, o desde cero en el constructor visual. Los recordatorios, además, se piden en el chat.

## Recordatorios

Escribe en el chat **«Recuérdame llamar al gestor mañana a las 9»**. JARVIS lo programa, te confirma el día y la hora, y lo verás en Automation. A su hora llega como aviso dentro de JARVIS y como notificación de macOS.

| Puedes decir | Por ejemplo |
|---|---|
| Un día y una hora | «el viernes a las cinco y media de la tarde», «el 15 de enero a las 10», «esta noche a las 9» |
| Un rato | «dentro de dos horas», «en media hora», «dentro de tres días a las 10» |
| Antes de algo | «la reunión del viernes a las 10, una hora antes» |
| Que se repita | «todos los días a las 8 y a las 20», «los martes y jueves a las 7 de la tarde», «todos los días menos los domingos…», «los días 1 y 15 de cada mes…», «el último viernes de cada mes…», «el último día laborable de cada mes…», «todos los años el 3 de mayo…» |
| Cada poco | «cada 8 horas», «cada media hora de 9 a 14», «cada hora de 9 a 13 y de 16 a 19 de lunes a viernes» |
| Con principio o final | «cada 8 horas durante 7 días», «todos los días a las 9 hasta el viernes», «… a partir del lunes», «los próximos tres lunes…», «del 2 al 8 de enero…», «los lunes de enero…» |

- **Si falta algo, te lo pregunta**: la hora, el día, hasta cuándo o de qué hora a qué hora. No lo inventa.
- **Si una fecha no cuadra, te lo dice**: «el viernes 2 de enero» cuando el 2 cae en sábado.
- **Cambiar uno recién creado**: di «mejor a las 11». Crea el nuevo y te pide permiso para quitar el anterior.
- **La fecha la calcula el programa a partir de tu frase**, no el modelo: el modelo se equivocaba en una de cada cuatro. Si la frase da varios momentos a la vez, sí decide el modelo. Lee la confirmación.
- **Si no dices si es de la mañana o de la tarde**, para hoy se toma la próxima vez que sea esa hora. Para otro día, de 7 a 12 es por la mañana y de 1 a 6 por la tarde.
- **Si JARVIS estaba cerrado** a esa hora, el aviso llega en cuanto se abre y dice para cuándo era.
- **Para verlos o quitarlos**, pregunta «¿qué recordatorios tengo?» o pide «quita el de llamar al gestor». Quitar uno te pide permiso.
- **Los ya cumplidos**, y los que llegan a su final, se apagan solos y quedan recogidos en Automation, donde se pueden borrar todos a la vez.
- **El día 29, 30 o 31 de cada mes** suena también en los meses que no llegan: ese mes, el último día.

No se puede pedir «cada dos días», «cada dos semanas», «cada tres meses», «cada 5 horas», ni saltarse festivos o fechas sueltas («menos el 25»). Te lo dice y propone lo más parecido.

## Primeros pasos

1. Entra en **Automation** y elige una plantilla, o pulsa **En blanco** o **Describir un flujo**.
2. En el constructor, añade bloques y une la salida de uno con la entrada del siguiente. Pulsa un bloque para configurarlo. Si algo falta, el propio bloque lo dice y no se puede activar.
3. **Ejecutar ahora** lo hace de verdad, sin esperar a la hora. Si el flujo espera un suceso, usa el último que haya ocurrido.
4. **Activar** lo pone en marcha. Si contiene acciones sensibles, te pregunta cuáles autorizas de antemano.

Un flujo nuevo nace siempre desactivado.

## Plantillas

| Flujo | Qué hace |
|---|---|
| Recordarme algo | Un aviso el día y a la hora que elijas |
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
| Fecha concreta | Llega ese día y esa hora. Ocurre una sola vez, y después el flujo se apaga |
| Horario | Llega la hora: cada día, ciertos días de la semana, cada mes, cada pocos minutos, o una expresión cron propia. Puede tener principio y final; después de la última vez, el flujo se apaga |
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
| Aviso | Una notificación en JARVIS y, si lo activas, también en macOS |
| Crear tarea | Una tarea en un proyecto, con plazo en días |
| Informe de proyecto | El informe con los datos reales |

## Usar datos de bloques anteriores

Escribe entre llaves dobles, o elige el dato con el botón de variables:

| Variable | Contiene |
|---|---|
| `{{trigger.document.title}}` | El título del documento que disparó el flujo |
| `{{trigger.run.result}}` | El resultado de la misión que acaba de terminar |
| `{{trigger.when}}` | La cita que lo ha disparado: «jueves 24 de diciembre a las 9:00» |
| `{{nodes.n2.text}}` | El texto que produjo el bloque `n2` |
| `{{now.date}}` | La fecha de hoy |

Solo sustituyen texto: no se ejecuta nada de lo que contengan.

## Permisos

Son los mismos que en el resto de JARVIS ([SECURITY.md](SECURITY.md)). Al activar un flujo con una acción sensible puedes autorizarla de antemano, pero solo si es **fija**: el mismo comando, la misma dirección. Si contiene variables, cada ejecución te pregunta, porque lo que se haría depende de datos que aún no existen. Las acciones externas (nivel 4) preguntan siempre. Si cambias el flujo, las autorizaciones se retiran y se vuelve a preguntar.

## Protecciones

- **Bucles.** Un flujo no puede dispararse a sí mismo, ni a través de otros. Las cadenas tienen un máximo de cinco eslabones.
- **Frecuencia.** Veinte ejecuciones por hora como máximo; se cambia en cada flujo.
- **Reintentos** con pausa entre intentos, hasta cinco.
- **Si el Mac estaba dormido**, una cita perdida hace menos de dos horas se ejecuta al despertar. Si hace más, se registra como perdida y no se ejecuta a deshora. Hay dos excepciones: una fecha concreta, que no tiene otra oportunidad, y los flujos que solo avisan. Esos se cumplen aunque sea tarde.
- **Si JARVIS se cierra a medias**, al volver continúa desde el último bloque terminado.

JARVIS tiene que estar en marcha para que se cumplan los horarios. Para que arranque solo al iniciar sesión, mira [INSTALLATION.md](INSTALLATION.md#arrancar-al-iniciar-sesión).

## Historial

Cada ejecución guarda qué recibió y qué produjo cada bloque, cuántos intentos hizo y por qué falló. **Reintentar** continúa desde el bloque que falló, sin repetir lo que ya se hizo. Una ejecución que espera tu autorización la muestra ahí mismo.

## Dónde está en el código

`automations/graph.py` (bloques, comprobaciones, variables), `engine.py` (ejecución) y `library.py` (plantillas). Los recordatorios son automatizaciones de un disparador y un aviso: `core/when.py` entiende la frase y `tools/builtin/reminders.py` los crea. Pruebas: `tests/test_automations.py`, `tests/test_reminders.py` y `frontend/e2e/automatizaciones.spec.ts`.
