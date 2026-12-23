# Instalar, configurar y mantener

## Requisitos

| | |
|---|---|
| Mac | Con chip de Apple. Con Intel, los modelos van muy lentos y la transcripción no funciona |
| Memoria | 16 GB recomendados. Con 8 GB, usa solo el modelo pequeño |
| Disco | 15 GB libres |
| Programas | Herramientas de Apple (`xcode-select --install`) y [Node.js](https://nodejs.org) 22 o posterior para construir la interfaz |
| Para la voz | `brew install ffmpeg` |
| Navegador | Safari o Google Chrome. La interfaz se prueba en los dos ([cómo](TESTING.md)) |

Todo lo demás se instala **dentro de la carpeta del proyecto**: Python, librerías, el motor de modelos y los modelos. No hace falta contraseña de administrador.

## Instalar

```bash
./jarvis setup
```

Descarga unos 12 GB, casi todo modelos. Se puede interrumpir: al repetir la orden continúa donde estaba. La interfaz ya funciona antes de que terminen los modelos; hasta entonces el chat dice qué falta.

- `./jarvis setup --sin-modelos` instala el programa y deja los modelos para luego.
- `./jarvis setup --sin-voz` se salta la transcripción.

Los modelos también se descargan, pausan y continúan desde Settings → Modelos.

## Uso diario

Doble clic en el icono **JARVIS** de esta carpeta. Arranca y abre <http://127.0.0.1:8420>, sin Terminal.

- **Tenerlo a mano:** arrástralo al Dock.
- **Volver a la página:** otro clic en el icono.
- **Cerrarlo:** clic derecho en el icono del Dock → Salir. Las misiones abiertas quedan en pausa.
- **La primera vez**, si la carpeta está en el Escritorio, Documentos o Descargas, macOS pregunta si JARVIS puede acceder a ella. Sin ese permiso no arranca. Se cambia en Ajustes del Sistema → Privacidad y seguridad → Archivos y carpetas.

El icono lo monta `./jarvis setup` para esta carpeta. Si la mueves, repite esa orden. Desde la Terminal se hace lo mismo con:

```bash
./jarvis start
```

Puedes cerrar la terminal: JARVIS sigue en marcha.

| Orden | Hace |
|---|---|
| `./jarvis stop` | Lo cierra ordenadamente. Las misiones abiertas quedan en pausa |
| `./jarvis restart` | Lo reinicia |
| `./jarvis status` | Si está en marcha, qué modelos ocupa y qué tiene pendiente |
| `./jarvis doctor` | Comprueba cada pieza y dice qué hacer si algo falla |
| `./jarvis logs` | Registro técnico en directo |

## Primeros minutos

1. En **Settings → General** pon tu nombre y cómo quieres que te responda.
2. En **Knowledge** sube un documento y pregunta por él en **Chat**.
3. En **Automation** activa «Resumen de cada mañana».
4. Decide en **Settings → Permisos** qué se hace sin preguntarte.
5. Si quieres dictar, enciende el micrófono en **Settings → Voz**. Está apagado hasta que tú lo digas.

## Configurar

Casi todo se cambia en Settings y se aplica al momento. Lo que afecta al arranque va en un archivo `.env` en la raíz (copia `.env.example`):

| Variable | De fábrica | Para qué |
|---|---|---|
| `JARVIS_PORT` | `8420` | Puerto de la interfaz |
| `JARVIS_DATA_DIR` | `./data` | Dónde guarda todo |
| `JARVIS_OLLAMA_URL` | `http://127.0.0.1:11535` | Motor de modelos |
| `JARVIS_MANAGE_OLLAMA` | `1` | `0` si prefieres arrancar tú el motor |
| `JARVIS_EXTERNAL_BASE_URL`, `JARVIS_EXTERNAL_API_KEY` | vacías | Proveedor externo compatible con OpenAI. No se usa hasta que además lo enciendas en Settings → Integraciones |

Si ya usas Ollama, no se tocan: el de JARVIS usa otro puerto y su propia carpeta de modelos. Para compartir el tuyo, pon `JARVIS_OLLAMA_URL=http://127.0.0.1:11434` y `JARVIS_MANAGE_OLLAMA=0`.

### Voces mejores

La lectura usa las voces de macOS. En Ajustes del Sistema → Accesibilidad → Contenido leído → Voz del sistema puedes descargar gratis «Mónica (mejorada)» o «Premium». Aparecerán en Settings → Voz. Ahí mismo puedes pedir que JARVIS conteste hablando a lo que le dictes.

### Arrancar al iniciar sesión

JARVIS no se instala en el arranque, porque eso modificaría tu sistema fuera de esta carpeta. Si lo quieres: Ajustes del Sistema → General → Ítems de inicio → **+** → elige el icono JARVIS de esta carpeta.

## Copias de seguridad

Cada día se copia la base de datos en `data/backups/` y se conservan las 14 últimas. Para una copia completa, con documentos y archivos de los agentes:

```bash
./jarvis backup
```

La deja en `backups/`. Guarda alguna fuera del Mac. Para recuperarla, con JARVIS parado:

```bash
./jarvis restore backups/jarvis-completa-20261223-030000.tar.gz
```

Antes de cambiar nada comprueba la copia y guarda la situación actual, así que siempre se puede deshacer.

## Actualizar

1. `./jarvis backup`
2. Pon el código nuevo en esta carpeta.
3. `./jarvis setup` y `./jarvis restart`.

Si hay cambios en los datos, se aplican solos al arrancar, con otra copia previa.

Cambiar la versión de Ollama: edita `OLLAMA_VERSION` y `OLLAMA_SHA` en `jarvis` (la huella está en la página de versiones de Ollama) y repite `./jarvis setup`.

## Mover la carpeta

Puedes cambiarle el nombre o ponerla en otro sitio:

1. `./jarvis stop`
2. Mueve la carpeta entera.
3. `./jarvis setup`. Adapta la instalación al sitio nuevo en un minuto; no repite las descargas ni toca tus datos.

Para pasar a otro Mac, instala JARVIS allí y recupera una copia completa. Esto último no se ha probado en otro equipo.

## Desinstalar

```bash
./jarvis stop
```

Después borra la carpeta. No queda nada en otro sitio.

## Problemas frecuentes

| Qué pasa | Qué hacer |
|---|---|
| «El modelo no está descargado» | Settings → Modelos, o `./jarvis setup` |
| La descarga va muy lenta | Acércate al router o usa la red de 5 GHz. Lo descargado no se pierde |
| «El puerto 8420 lo usa otro programa» | Cambia `JARVIS_PORT` en `.env` |
| Todo va lento o el Mac se atasca | Settings → Modelos: usa el modelo pequeño también para los agentes que tengan el grande, o baja el contexto |
| Dejé un trabajo en marcha y al volver estaba a medias | El Mac se durmió: tenía la tapa cerrada, o poca batería y sin enchufar. Sigue al despertar; si la ves en pausa, pulsa Reanudar |
| Escribe mucho más despacio que otros días | Mira la batería. Cuando está casi agotada, macOS frena el chip y el modelo va a un tercio de su velocidad. Enchúfalo a su cargador: con uno de móvil (20 W) sigue lento hasta que la batería se recupera |
| La primera respuesta tarda más | El modelo se está cargando. Se queda en memoria 10 minutos (configurable) |
| «La sesión no es válida» | Recarga la página |
| «La carpeta se ha movido desde que se instaló» | `./jarvis setup` ([más arriba](#mover-la-carpeta)) |
| Un PDF «no tiene texto» | Está escaneado. JARVIS no lee imágenes; pásalo antes por el reconocimiento de texto de Vista Previa |
| No oigo la voz o no transcribe | `./jarvis doctor` dice qué falta |
| Activé los avisos de macOS y no salen | macOS los envía en nombre de «Editor de Scripts»: permítelo en Ajustes del Sistema → Notificaciones |
| Quiero empezar de cero | `./jarvis stop`, mueve la carpeta `data` a otro sitio y `./jarvis start` |
