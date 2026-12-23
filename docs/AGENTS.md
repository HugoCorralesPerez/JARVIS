# Agentes y misiones

## El equipo

Cada agente es un oficio: sus instrucciones, sus herramientas y su techo de permisos. No comparten nada de eso, así que el Estratega no puede ejecutar código aunque se lo pidan, y el Investigador no puede modificar tus archivos.

| Agente | Qué hace | Techo | Entrega |
|---|---|---|---|
| **JARVIS** | Habla contigo, decide quién hace cada cosa, supervisa y presenta. Programa tus recordatorios | 2 | Respuestas y resultados de misiones |
| **Investigador** | Busca en tus documentos y, si lo autorizas, en la web. Contrasta fuentes | 4 | Hallazgos con citas y contradicciones |
| **Programador** | Escribe código y pruebas, las ejecuta y corrige | 3 | Código que pasa sus pruebas |
| **Analista** | Consulta CSV, Excel y bases de datos con SQL, dibuja gráficos | 3 | Cifras que salen de una consulta |
| **Estratega** | Planes con prioridades, dependencias y riesgos | 1 | Un plan o un proyecto |
| **Gestor** | Tareas, fechas y retrasos con los datos reales | 1 | Estado, problemas y acciones |
| **Auditor** | Revisa el trabajo de los demás | 3 | Veredicto, problemas y correcciones |

Las herramientas exactas de cada uno están en [TOOLS.md](TOOLS.md) y en Agents, donde puedes cambiar instrucciones, herramientas, permisos y modelo. «Restaurar» devuelve los originales.

**Crear uno propio:** Agents → Crear agente. Necesita un oficio, unas instrucciones y las herramientas justas. Aparece en el planificador al instante.

## Tres formas de trabajar

| | Cuándo | Quién coordina |
|---|---|---|
| **Chat** | Preguntas y encargos cortos | JARVIS responde, usa herramientas o delega en un especialista y espera |
| **Encargo** | Un trabajo para un agente concreto | Tú. Desde Agents o desde una tarea de un proyecto |
| **Misión** | Un objetivo de varios pasos | JARVIS. Desde Home, el chat o una automatización |

## Cómo funciona una misión

1. **Entender y planificar.** JARVIS recibe el objetivo, lo que sabe de ti y qué archivos hay. Devuelve entre una y seis tareas, cada una con agente, instrucciones completas, resultado comprobable y dependencias. El formato está forzado: no puede inventar un agente, crear dependencias circulares ni encargar un archivo a quien no puede escribirlo. Si pone aparte las pruebas de un programa, se juntan con la tarea de quien lo escribe: quien programa prueba lo suyo. Si añade tareas que no has pedido, se le devuelve para que las quite.
2. **Tu visto bueno.** Ves el plan antes de empezar. Puedes aprobarlo, editarlo, o rechazarlo con un comentario para que lo rehaga. Se desactiva en Settings → Autonomía.
3. **Ejecutar.** Las tareas sin dependencias pendientes empiezan. Cada agente trabaja en un espacio común, recibe los resultados que necesita y sabe de qué se encargan los demás, para no hacerlo él. Si escribe el documento en su respuesta en lugar de en el archivo, se guarda donde tocaba. Un cambio que dejaría roto un programa que funcionaba no se guarda.
4. **Comprobar.** El programa verifica hechos: que el archivo prometido existe, que el código es válido, que las pruebas pasan, que las páginas pueden arrancar, que dice haber creado lo que de verdad creó, que no presume de una biblioteca que no usa y que unos datos al azar no se presentan como reales. Un fallo aquí nunca se aprueba.
5. **Auditar.** El Auditor compara el resultado con el encargo. Ve cómo ha quedado cada cosa, no los fallos que ya se corrigieron. Si pide correcciones, vuelven al agente con su trabajo delante. No puede exigir una biblioteca que aquí no se puede instalar, salvo que la pidas tú.
6. **Recuperar.** Agotados los intentos, el coordinador decide una sola vez: reintentar con otro encargo, cambiar de agente, seguir sin esa tarea o abandonarla. Si aun así queda un trabajo entregado con fallos, como un programa con pruebas que no pasan, se acepta a sabiendas: quien sigue recibe la lista de fallos, y tú también. Si no hay nada entregado, lo que dependía de ello no se intenta a ciegas.
7. **Presentar.** JARVIS redacta el resultado usando solo lo que ha entregado el equipo, y el Auditor lo revisa entero. Si queda algo sin hacer o entregado con fallos, el programa lo añade al final, lo cuente o no el modelo.

### Investigar sin fuentes

De fábrica, internet está apagado. Si pides investigar algo que tampoco está en tus documentos, el Investigador solo tiene lo que recuerda el modelo, que puede estar equivocado o anticuado. El programa te lo avisa tres veces, lo cuente o no el modelo: en el plan, antes de aprobarlo, con un enlace para activar internet; al principio del documento, y al final del resultado.

En Activity → Misiones ves cada paso, lo que se han dicho los agentes, las decisiones con su motivo, los archivos y el consumo.

### Con qué cuenta el código que escriben

Python 3.13 con numpy, pandas, matplotlib, openpyxl y pytest, y Node sin paquetes. Sin internet y sin instalar nada sobre la marcha: si el Programador usa otra biblioteca, el programa se lo dice en cuanto escribe el archivo. Para añadir una, apúntala en `scripts/sandbox-requirements.txt` y ejecuta `./jarvis setup`.

Por eso los prototipos salen con lo que trae Python (`http.server` y `sqlite3`) o como una página suelta. Un servidor no puede arrancar ahí dentro, así que las pruebas le entregan las peticiones directamente con `probar_web`. Además, cada vez que se pasan las pruebas, el programa pide por su cuenta las páginas de la web: un prototipo llegó a pasar sus ocho pruebas, todas sobre la base de datos, con la web fallando en cualquier petición. También se comprueba que el JavaScript de cada página se pueda leer. Para verlo funcionar en tu navegador, ejecútalo tú desde la Terminal.

Cada ronda de pruebas corre en una copia desechable de la carpeta. Así, lo que escriben las pruebas ni rompe la ronda siguiente ni acaba en lo que te entregan. Al guardar un programa con datos, el Programador recibe ya escrito el principio de sus pruebas, con los nombres de su código, para que cada una empiece vacía. Si usan `probar_web`, ese archivo se queda al lado y las puedes lanzar tú con `pytest`.

### Estados

`en cola` → `planificando` → `espera tu visto bueno` → `en marcha` ⇄ `espera tu autorización` → `terminada`, `fallida` o `cancelada`. En cualquier momento, `en pausa`.

Trabajan dos misiones a la vez, porque comparten el modelo; las demás hacen cola y lo dicen. La que espera tu respuesta deja su sitio, así que no frena a las otras.

**Pausar** detiene el trabajo en un punto seguro y lo guarda en disco. **Reanudar** continúa desde ahí, también tras apagar el Mac. Una misión que se queda sin presupuesto o sin modelo queda en pausa, no se pierde.

Mientras hay una en marcha, JARVIS evita que el Mac se duerma por inactividad; esperar tu respuesta no cuenta. Con menos de un 20 % de batería y sin enchufar deja que se duerma, y al despertar sigue. La tapa cerrada siempre lo duerme. Se desactiva en Settings → Autonomía.

### Límites

| Límite | De fábrica |
|---|---|
| Tiempo de cómputo (no cuenta la espera a que respondas) | 45 minutos |
| Llamadas al modelo | 120 |
| Usos de herramientas | 120 |
| Tokens | 1.000.000. Cada llamada vuelve a contar la conversación entera, así que suben deprisa |
| Intentos por tarea | 2 |
| Tareas a la vez | 1 |
| Pasos de un agente en una tarea | Entre 12 y 24, según el agente |
| Repetir la misma acción con los mismos datos | 2 veces; a la tercera se le avisa y se corta |
| Longitud de una respuesta | 4.096 tokens, unas seis páginas. Si no cabe, sigue donde se quedó. Quien escribe archivos puede llegar al doble si la conversación deja sitio |

Se cambian en Settings → Autonomía o para una misión concreta. Tareas a la vez está en 1 porque el Mac tiene una sola GPU: dos generaciones simultáneas van más lentas que en fila.

### La autonomía no salta permisos

Una misión usa las mismas herramientas y permisos que el chat. Si necesita ejecutar código, se detiene y te lo enseña. Puedes autorizarlo una vez o para toda la misión ([SECURITY.md](SECURITY.md)).

## Modelos

Todos los agentes usan **Qwen 3.5 de 4B**. El de 9B está instalado y puedes asignarlo a cualquiera en Settings → Modelos.

Medido en este Mac (M5, 16 GB) el 23 de diciembre de 2026 con `scripts/bench_models.py`: 31 encargos reales de JARVIS, una vuelta por modelo y sin reintentos.

| | 4B | 9B |
|---|---|---|
| Elegir herramienta | 9/9 | 8/9 |
| Consultar datos | 2/3 | 2/3 |
| Escribir código | 2/3 | 3/3 |
| Planificar | 1/1 | 1/1 |
| Auditar | 3/3 | 3/3 |
| Memoria | 8/8 | 8/8 |
| Responder con fuentes | 4/4 | 4/4 |
| **Total** | **29/31** | **29/31** |
| Escribe | 40 tokens/s | 14 tokens/s |
| Empieza a responder | 1,4 s | 2,6 s |
| Memoria que ocupa | 3,6 GB | 5,3 GB |

Aciertan lo mismo y el 9B tarda unas tres veces más, así que no compensa como modelo general.

**¿Y para el Programador?** En esa tabla el 9B programa mejor, así que se midió aparte: tres encargos completos, en los que el agente escribe, prueba y corrige como en una misión, y al final se le pasan pruebas que no conoce.

| | 4B | 9B |
|---|---|---|
| Código correcto a la primera, sin poder probarlo | 6/12 | 9/12 |
| Elegir la herramienta adecuada para programar | 8/8 | 5/8 |
| Programas correctos al terminar el encargo | 6/6 | 3/3 |
| Tiempo por encargo | 5,5 minutos de media | 6,4 minutos de media |

El 9B acierta más a la primera, pero el 4B corrige lo suyo al ver fallar sus pruebas y llega al mismo sitio antes y con menos memoria. Por eso todos siguen con el 4B. En dos de sus seis encargos, el programa estaba bien y aun así no lo dio por terminado a tiempo.

**En qué fallaron.** El 4B perdió un importe al leer cifras como `1.234,50`. El 9B dijo que no encontraba una garantía sin haberla buscado. Ninguno calculó un porcentaje en su primera consulta.

**Qué no demuestra esta tabla**

- Con una vuelta, un caso de diferencia puede ser azar. Los encargos completos son dos vueltas con el 4B y una con el 9B.
- La velocidad es con el Mac libre. Con otras aplicaciones trabajando baja a unos 20 tokens/s, y con la batería casi agotada, a 10.
- Los casos de código del 4B se midieron aparte, después de corregir la prueba, que no admitía mirar antes la carpeta.
- Al terminar con el 9B, el Mac usaba 4,5 GB de memoria de intercambio. Con más memoria libre podría ir más rápido.
- No se ha probado a tener los dos cargados a la vez.
