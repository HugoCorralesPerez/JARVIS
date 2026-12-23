# JARVIS

Un sistema operativo personal asistido por IA que vive en tu Mac. Conversa contigo, recuerda lo que importa, consulta tus documentos, organiza tus proyectos y reparte el trabajo entre un equipo de agentes que usan herramientas de verdad.

Todo ocurre en local: los modelos, los datos y la voz. Sin cuentas, sin suscripciones y sin enviar nada fuera.

![Command Center: dos agentes trabajando, las misiones en marcha y las tareas pendientes](docs/capturas/command-center.jpg)

## Empezar

En un Mac con chip de Apple:

```bash
git clone https://github.com/HugoCorralesPerez/JARVIS.git && cd JARVIS
```

```bash
./jarvis setup
```

```bash
./jarvis start
```

`setup` descarga los modelos (unos 12 GB) y se puede interrumpir y repetir. `start` abre <http://127.0.0.1:8420>. Desde entonces basta con hacer doble clic en el icono **JARVIS** de esta carpeta. Requisitos y configuración, en [INSTALLATION.md](docs/INSTALLATION.md).

## Qué hace

| Sección | Para qué |
|---|---|
| **Command Center** | Pedir algo, ver qué está pasando y qué espera tu respuesta. Los paneles se ordenan a tu gusto |
| **Chat** | Conversar con contexto, herramientas, citas a tus documentos, recordatorios y voz |
| **Agents** | El equipo: siete oficios con sus instrucciones, herramientas y permisos. Puedes crear los tuyos |
| **Projects** | Kanban, lista, calendario, cronograma y panel. Una frase se convierte en un plan con tareas, fechas y dependencias |
| **Automation** | «Cuando ocurra X, haz Y», con constructor visual, historial y reintentos |
| **Knowledge** | Tus documentos y lo que JARVIS sabe de ti, con su origen. Todo se puede corregir y borrar |
| **Activity** | Cada misión, cada herramienta usada, cada decisión y cada error |
| **Settings** | Modelos, memoria, permisos, integraciones y voz |

| | |
|---|---|
| ![Una conversación que responde con las citas de los documentos](docs/capturas/chat.jpg) **Chat**, con las fuentes de cada dato | ![Tablero kanban de un proyecto](docs/capturas/proyecto.jpg) **Projects**, en su vista kanban |
| ![Constructor visual de automatizaciones](docs/capturas/automatizacion.jpg) **Automation**, el constructor visual | ![El equipo de agentes](docs/capturas/agentes.jpg) **Agents**, el equipo |

Son capturas de JARVIS funcionando con sus modelos locales. Los datos son los de ejemplo, de un taller de cerámica inventado.

## Cómo se mantiene bajo control

- Consultar y crear archivos en su espacio de trabajo es automático. **Modificar, ejecutar o salir a internet te lo pregunta**, enseñando exactamente qué va a hacer.
- El código de los agentes corre aislado: sin red, sin acceso a tu carpeta personal, con límites.
- El micrófono está apagado hasta que lo enciendes, y solo escucha mientras grabas.
- Cada resultado pasa comprobaciones que no dependen del modelo, y después un auditor.

## Documentación

| | |
|---|---|
| [INSTALLATION](docs/INSTALLATION.md) | Instalar, configurar, copias, problemas frecuentes |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Cómo está hecho, por qué, y cómo ampliarlo |
| [AGENTS](docs/AGENTS.md) | El equipo, las misiones y los modelos |
| [MEMORY_SYSTEM](docs/MEMORY_SYSTEM.md) | Qué recuerda, qué no, y cómo busca |
| [AUTOMATIONS](docs/AUTOMATIONS.md) | Bloques, variables y protecciones |
| [SECURITY](docs/SECURITY.md) | Permisos, aislamiento, privacidad y lo que no cubre |
| [TESTING](docs/TESTING.md) | Las pruebas y cómo ejecutarlas |
| [API](docs/API.md) · [TOOLS](docs/TOOLS.md) | Referencia generada desde el código |
| [PROJECT_STATUS](PROJECT_STATUS.md) | Qué funciona, qué falta y limitaciones conocidas |
| [ROADMAP](ROADMAP.md) · [CHANGELOG](CHANGELOG.md) | Lo siguiente y lo hecho |

## Estructura

```
JARVIS.app        El icono que lo abre y lo cierra. Lo monta ./jarvis setup
jarvis            La orden que instala, arranca, comprueba y copia
backend/jarvis/   Servidor (Python)
frontend/         Interfaz (React)
tests/            Pruebas del servidor
scripts/          Construcción, pruebas, comparativa de modelos, documentación
data/             Tus datos. No se comparte ni se sube a Git
.runtime/         Programas y modelos descargados. Se puede regenerar
```

## Licencia

[MIT](LICENSE). Los modelos y programas que descarga `./jarvis setup` conservan [sus propias licencias](docs/ARCHITECTURE.md).
