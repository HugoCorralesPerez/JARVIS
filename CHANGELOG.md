# Cambios

## 0.1.0 · 23 de diciembre de 2026

Primera versión completa.

**Núcleo.** Base de datos única con migraciones y copias automáticas. Puerta de modelos con selección por agente, reintentos, límites y métricas. 34 herramientas con cinco niveles de permiso y ejecución aislada.

**Cerebro.** Conversaciones con herramientas, adjuntos, citas y modo privado. Memoria con reglas de relevancia, contradicciones, versiones y olvido real. Conocimiento con búsqueda por palabras y por significado en más de diez formatos.

**Equipo.** Siete agentes y misiones con planificación, dependencias, comprobaciones, auditoría, correcciones, pausa y continuación tras un apagón.

**Organización.** Proyectos con cinco vistas y calendario calculado. Automatizaciones con 15 bloques, constructor visual y siete plantillas. Recordatorios desde el chat, de una vez o repetidos, con principio y final: «recuérdame la pastilla cada 8 horas durante 7 días».

**Voz.** Dictado y lectura en local, siempre a petición.

**Icono.** `JARVIS.app` abre y cierra JARVIS sin Terminal. Sustituye a `JARVIS.command`, que abría una ventana.

**Interfaz.** Ocho secciones, búsqueda global, avisos, atajos de teclado y versión para pantallas pequeñas.

### Corregido durante las pruebas con modelos reales

- Un cambio de costumbre («por la mañana» → «por la tarde») se tomaba por una repetición y se perdía. Ahora solo se funden dos recuerdos si dicen lo mismo palabra por palabra o si el modelo lo confirma.
- Algunas contradicciones no se detectaban porque el parecido entre ambas frases era bajo. El umbral se ha recalibrado con textos en español.
- Los fragmentos de documento eran demasiado largos y diluían la respuesta. Han pasado de 1.400 a 800 caracteres.
- El tiempo restante de una descarga usaba la media desde el principio y engañaba al cambiar la conexión. Ahora usa el último minuto.
- El plan podía prometer un archivo distinto del pedido. Ahora tiene que entregar los que nombras, y si falta alguno el resumen lo dice.
- El Auditor llegó a aprobar un trabajo con una nota de 5 sobre 100. Ya no pone nota: repasa punto por punto y no puede contradecirse.
- Al guardar un recuerdo, el modelo añadía detalles que nadie había dicho. Esos recuerdos quedan como propuesta.
- Un recuerdo dado por viejo se puede recuperar.
- Al pedir un recordatorio, el modelo se equivocaba de fecha en una de cada cuatro frases. Ahora la calcula el programa.
- Algunas frases se entendían a medias y sin avisar: «todos los días menos los domingos» quedaba en solo los domingos, y «lunes a las 9», sin «el», en hoy. Ahora, lo que no se entiende se pregunta o se dice.
- «El día 31 de cada mes» se saltaba los meses cortos. Ahora suena el último día.
- En la hora que se repite en octubre, un horario «cada hora» podía saltar antes de tiempo.
- El Programador se atascaba al corregir un archivo si no copiaba el fragmento con los espacios exactos. Ahora se admite, se le enseña el texto real y los errores de sintaxis se dicen al escribir.
- Si una herramienta fallaba, el modelo podía dar el encargo por hecho. Ahora se le dice sin rodeos y, si aun así falla, el chat lo señala debajo de la respuesta.
- El modelo citaba fuentes que no existían y llamaba «JARVIS» al usuario. Las dos cosas se eliminan del texto.
- Algunas conversaciones recibían un título que no tenía que ver. El nombre se pide ahora aparte y, si no comparte ninguna palabra con tu mensaje, se usa tu mensaje.
- La velocidad del modelo salía inflada cuando la respuesta era solo una herramienta.
- Activar un flujo justo después de editarlo podía decir que estaba incompleto.
- La portada tardaba a veces un segundo de más en mostrar sus datos la primera vez.
- Con la memoria apagada, el modelo aún podía guardar o consultar recuerdos si se lo pedías. Ahora no puede, y te lo dice en vez de prometer que lo recordará.
- Los avisos de macOS no saltaban cuando un trabajo se quedaba esperando tu permiso.
- Un archivo o un informe largo se cortaba al llegar al máximo por respuesta, y el modelo lo daba por escrito. Por eso el ejemplo del encargo se quedaba sin informe. Ahora el corte se detecta y se repite con más espacio, y las respuestas largas continúan donde se quedaron.
- El plan y el coordinador podían pasar un informe a un agente que no puede escribir archivos. Ahora solo a quien puede.
- El Estratega y el Gestor no podían leer los archivos que dejaba el equipo. Ahora sí.
- Al presentar el resultado, JARVIS podía decir que había corregido un archivo sin tocarlo. Ahora solo puede corregir su texto, y el programa añade la lista de lo que no se ha hecho.
- Una misión entera podía perderse por una sola tarea con pegas, incluso por una sospecha equivocada sobre su texto. Ahora lo entregado se conserva, los demás agentes saben con qué fallos lo reciben y JARVIS te los enumera al final.
- El Auditor rechazaba documentos completos por «estar cortados»: le llegaba un extracto sin decirle que lo era. Ahora se le dice y ve bastante más.
- El Auditor devolvía trabajos por fallos ya corregidos, porque leía el historial entero. Ahora ve cómo ha quedado cada cosa.
- Un agente podía adelantarse y hacer también la tarea del siguiente. Ahora sabe de qué se encargan los demás.
- La misión de ejemplo no cabía en los límites de fábrica y se quedaba en pausa antes del informe. Ahora caben 120 llamadas y un millón de tokens.
- El Analista, sin datos que analizar, se los inventaba y sacaba estadísticas de ellos. El plan ya no le da tareas sin datos y, si un programa los genera al azar, el resultado tiene que decirlo.
- El plan añadía por su cuenta tareas que nadie había pedido, como un análisis de riesgos. Ahora se le devuelve para que las quite.
- Un agente escribía a veces el informe entero en su respuesta en lugar de en el archivo y tenía que repetirlo. Ahora JARVIS lo guarda donde tocaba, con los permisos de siempre.
- Una edición que rompía un programa o una página que funcionaba se guardaba con un aviso, y al modelo le costaba salir del enredo. Ahora no se guarda y se le dice por qué.
- Un programa o su informe podían decir que usaban FastAPI o React sin usarlos, solo porque la investigación los recomendaba. Ahora se compara con el código.
- El freno de repeticiones impedía al Programador volver a pasar sus pruebas tras corregir el código. Ahora solo cuenta lo que se repite sin haber cambiado nada.
- El auditor exigía bibliotecas que aquí no se pueden instalar, como FastAPI. Ahora sabe cuáles hay, y lo imposible se quita de su dictamen salvo que lo pidas tú.
- «Dentro de 23 horas» es ahora «mañana»: pasado medio día, las fechas siguen el calendario.
- Un informe sin fuentes podía acabar con una lista de referencias inventadas. El programa quita las citas que no corresponden a nada consultado.
- El Programador no podía probar una web, porque en el entorno aislado no hay red y un servidor no arranca. Ahora tiene `probar_web`, que entrega la petición directamente al programa. Y si no lo usa, el programa pide las páginas él mismo al pasar las pruebas.
- Las pruebas del Programador se estorbaban al usar todas la misma base de datos, y lo que dejaba una ronda rompía la siguiente: podía pasar diez minutos arreglándolas. Ahora cada ronda corre en una copia limpia y recibe escrito cómo empezar cada prueba con sus propios datos.
- Cuando la conversación no cabía entera, el modelo veía trozos de sus propios archivos y al reescribirlos copiaba el hueco. Ahora no se le enseñan a medias, y un archivo con esa marca no se guarda.
- Una errata en un nombre (`estadoEmoji` por `estado_emoji`) no se veía hasta llegar a esa línea. Ahora se dice al guardar el archivo. Tampoco se da por bueno un programa que nadie ha ejecutado.
- Un prototipo podía pasar todas sus pruebas de Python y tener la pantalla muerta por un error en su JavaScript. Ahora se comprueba al escribir la página y otra vez al darla por buena.
- El Programador elegía bibliotecas que no están en el entorno aislado, como Flask, y lo descubría al ejecutar. Ahora se le avisa al escribir el archivo y se le dice con qué cuenta.
- Si se investigaba sin fuentes (internet apagado y nada en tus documentos), el resultado parecía contrastado. Ahora se avisa en el plan, en el documento y en la entrega.
- Ese aviso desaparecía de la entrega si el Investigador leía después un archivo de otro agente. Lo que escribe el equipo ya no cuenta como fuente.
- Dos misiones esperando tu respuesta dejaban en cola a todas las demás. Ahora ceden su sitio, y la que hace cola explica por qué.
- El resumen del plan podía cambiar números que no eran suyos: «permite añadir una tarea» acababa en «añadir 3 tarea». Ahora solo se corrige en cuántas tareas se divide el trabajo.
- Al Programador se le rechazaban comprobaciones correctas, como `python -c "print(1); print(2)"`, por el punto y coma. Entre comillas ya se admite: nada pasa por un terminal.
- Si te ibas con una misión en marcha, el Mac se dormía a los pocos minutos y el trabajo se quedaba parado. Ahora sigue despierto mientras haya trabajo, salvo con poca batería.
- El plan separaba escribir un programa de probarlo, y el segundo agente empezaba de cero. Ahora son una sola tarea.
- Tras cambiar unas líneas de un archivo, los agentes lo releían a trozos para ver cómo había quedado. Ahora el resultado del cambio ya lo enseña.
- Si movías la carpeta del proyecto, `./jarvis setup` fallaba y JARVIS no arrancaba. Ahora se adapta sin repetir descargas.
- Si JARVIS se actualizaba con una pestaña abierta, al cambiar de sección podía fallar. Ahora la pestaña carga la versión nueva y va adonde ibas.
- Al cancelar o borrar una tarea, las que esperaban por ella seguían marcadas como bloqueadas.
- «Leer las respuestas en voz alta» leía también las de lo escrito. Ahora solo contesta hablando a lo que dictas, y Safari también la deja sonar. Cortarla antes de que empiece ya no muestra un error.
- En Safari, las métricas se salían de la pantalla en ventanas estrechas.
- Las páginas web llegaban con sus menús delante y gastaban la memoria del modelo. Ahora se quitan. Si una fuente está saturada, se espera y se reintenta una vez.

### Seguridad reforzada

- El código aislado no ve qué otros programas tienes abiertos ni deja procesos en marcha al terminar.
- El lector de documentos solo puede abrir el documento que está leyendo.
- Ninguna herramienta sigue enlaces que apunten fuera de su espacio de trabajo.
