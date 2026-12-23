# Memoria y conocimiento

Son dos cosas distintas. La **memoria** es lo que JARVIS sabe de ti. El **conocimiento** son tus documentos. Ambas están en Knowledge, y ambas las puedes ver, corregir y borrar.

## Memoria

### Qué tipos hay

| Tipo | Qué contiene | Ejemplo | Se revisa si no se usa en |
|---|---|---|---|
| Inmediata | La conversación actual | Lo que has dicho hace un momento | No se guarda aparte |
| Preferencia | Gustos y formas de trabajar | «Prefiere informes de una página» | 1 año |
| Conocimiento | Hechos estables sobre ti | «Su socia Marta lleva la contabilidad» | 6 meses |
| Proyecto | Datos y decisiones de un proyecto | «Se decidió usar PostgreSQL» | 3 meses |
| Episodio | Algo que ocurrió | «Misión completada: comparar presupuestos…» | No caduca |

### Qué se guarda y qué no

JARVIS no lo guarda todo. Un mensaje pasa por estos filtros, en orden:

1. **¿Hay algo que aprender?** Una criba sin modelo descarta preguntas, saludos y mensajes cortos. Así no se gasta una llamada en cada frase.
2. **¿Es duradero?** El modelo extrae solo lo que seguirá siendo útil dentro de semanas, convierte «mañana» en una fecha y le da una importancia del 1 al 10. Por debajo del mínimo (5, configurable) se descarta. Si lo pides tú («recuerda que…»), se guarda siempre.
3. **¿Es un secreto?** Contraseñas, claves, tarjetas, cuentas y documentos de identidad se rechazan, aunque lo pidas.
4. **¿Es delicado?** Salud, ideología o finanzas personales quedan como propuesta hasta que lo confirmes.
5. **¿Lo has dicho tú?** Solo se aprende de tus mensajes. Lo que venga de un documento, una web o de un agente queda como propuesta.
6. **¿Ya lo sabía?** Si dice lo mismo que otro recuerdo, lo refuerza en vez de repetirlo.

Se apaga entero en Settings → Memoria, o por conversación con el modo privado.

### Contradicciones

Al guardar algo se buscan recuerdos del mismo asunto. Si no dicen exactamente lo mismo, el modelo decide si el nuevo repite, actualiza, contradice o no tiene que ver:

- Si **lo has dicho tú expresamente**, el nuevo sustituye al anterior. El antiguo no desaparece: queda en su historial.
- Si es **algo deducido** y choca con un recuerdo que habías confirmado, no se decide por ti: aparece un aviso con las dos versiones para que elijas.

El parecido entre frases no basta para decidir: «reuniones por la mañana» y «reuniones por la tarde» se parecen un 97 %. Por eso dos recuerdos solo se dan por iguales sin consultar al modelo cuando sus palabras con contenido coinciden.

### Cómo se usa

En cada mensaje JARVIS lee tus preferencias importantes y hasta ocho recuerdos relacionados con lo que preguntas (configurable). La respuesta indica cuáles usó. La relación se mide por palabras y por significado, y pesan más los importantes, los confirmados y los recientes.

### Obsolescencia

Una vez al día caduca lo que tenía fecha de fin y se marca «por revisar» lo que lleva demasiado sin usarse. Un recuerdo por revisar pesa menos; confírmalo, corrígelo u olvídalo desde Knowledge → Memoria.

### Origen y olvido

Cada recuerdo dice de dónde salió (con enlace a la conversación o a la misión), cuándo y cómo ha cambiado. Olvidar lo borra del disco, no solo de la lista. Puedes exportar todo en un archivo legible, o vaciar la memoria completa escribiendo OLVIDAR.

## Conocimiento

### Documentos

Lee PDF, Word, PowerPoint, Excel, CSV, Markdown, texto, HTML, EPUB, RTF, ODT y código. Súbelos, arrástralos o déjalos en `data/inbox/`, que se vigila sola. Se organizan en carpetas y proyectos. Un PDF escaneado sin texto se rechaza con un aviso: no hay lectura de imágenes.

### Búsqueda

1. Cada documento se divide en fragmentos de unos 800 caracteres, respetando títulos y párrafos, con su página.
2. De cada fragmento se guardan las palabras (FTS5) y un vector con su significado (EmbeddingGemma, en tu Mac).
3. Una consulta busca de las dos formas y fusiona ambas listas. Un fragmento sin palabras en común solo aparece si el parecido es real.

Si falta el modelo de búsqueda, funciona por palabras y la interfaz lo dice. Al instalarlo, se completa lo pendiente.

Los umbrales salen de medir con textos en español, no de copiar valores de otros proyectos:

| | Parecido |
|---|---|
| Pregunta y su respuesta en un documento | 0,25 a 0,65 |
| Pregunta ajena a los documentos | hasta 0,22 |
| Pregunta y recuerdo pertinente | 0,41 a 0,59 |
| Pregunta y recuerdo ajeno | hasta 0,26 |
| Dos recuerdos sin relación | hasta 0,47 |
| Dos recuerdos que se contradicen | 0,59 a 0,97 |

Con fragmentos de 800 caracteres acertó las diez preguntas de la medición; con 1.400, nueve. Si cambias el modelo de búsqueda en Settings → Modelos, todo se vuelve a indexar solo, pero estos valores (`ALIKE`, `RELATED`, `FOUND` y `PRESENT` en el código) habría que medirlos de nuevo.

### Citas

Cada fragmento consultado recibe un número. La respuesta lo cita como [1], y al pulsarlo se abre el documento en ese punto. Los números los asigna el programa, no el modelo, así que una cita siempre lleva a un texto que existe. Que ese texto respalde la frase es lo que debes comprobar.

## Dónde está en el código

`memory/service.py`, `knowledge/service.py`, `knowledge/chunking.py`, `knowledge/parsers.py`, `core/redact.py`, `core/vectors.py` y `core/search.py`. Pruebas: `tests/test_memory.py`, `test_knowledge.py` y, con los modelos reales, `test_real.py`.

## Confirmar y recuperar

- **Lo que añade el modelo no se da por bueno.** Si un recuerdo contiene algo que no has dicho tú, queda como propuesta hasta que lo confirmes.
- **Un recuerdo sustituido no se pierde.** En su ficha, «Sigue siendo cierto» lo vuelve a activar.
- **Cuánto acierta.** Al comparar un recuerdo nuevo con otro anterior, el modelo de 4B acertó 43 de 47 casos de prueba. Los fallos fueron con datos parecidos de personas o animales distintos.
