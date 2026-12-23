# Lo siguiente

Ordenado por lo que más aportaría. Nada de esto está empezado: si algo aparece aquí, hoy no existe en JARVIS.

## Próximo

| Qué | Por qué | Cómo encaja |
|---|---|---|
| Leer documentos escaneados | Hoy un PDF sin texto se rechaza | El reconocimiento de texto de macOS (Vision) es gratuito y local. Un lector más en `knowledge/parsers.py` |
| Entender imágenes | Qwen 3.5 admite imágenes y JARVIS no se las pasa | Adjuntos de imagen en el chat y en `llm/ollama.py` |
| Calendario y recordatorios del Mac | Los plazos y los recordatorios viven solo en JARVIS | Herramientas de nivel 0 para leer y de nivel 2 para escribir, con el permiso de macOS |
| Copia cifrada | Las copias van sin cifrar | Contraseña elegida por ti y guardada en el llavero |

## Después

| Qué | Condición |
|---|---|
| Correo: leer y preparar borradores | Conectar una cuenta tuya. Enviar sería siempre nivel 4 |
| Navegador con tu sesión | Solo si las fuentes actuales se quedan cortas: es el mayor riesgo de seguridad de esta lista |
| Conectores MCP | Permitiría usar cientos de integraciones existentes. Cada herramienta ajena necesitaría un nivel asignado por ti |
| Usar JARVIS desde el móvil | Hoy solo escucha en este Mac. Haría falta un túnel privado y un segundo factor |
| Aplicación de macOS | Atajo global y barra de menús. Hoy basta con añadirlo al Dock desde Chrome o Safari |
| Aislar el código en una máquina virtual | Si Apple retira `sandbox-exec` |

## Modelos

- **Apple Intelligence.** macOS incluye un modelo local que JARVIS podría usar para tareas cortas sin gastar memoria extra. Está desactivado en este Mac, y activarlo es decisión tuya. Sería un conector más en `llm/`.
- **Modelos nuevos.** Se comparan con `scripts/bench_models.py` antes de cambiar nada. No hace falta tocar código: se eligen en Settings → Modelos.
- **Un modelo externo de pago** para encargos difíciles: el conector existe y está apagado. Necesita tu clave y tu autorización.

## Descartado por ahora

- **Escucha permanente.** Contradice la regla de que el micrófono solo se abre cuando tú lo pides.
- **Permisos automáticos para modificar archivos o salir a internet.** El sistema no lo permite a propósito.
- **Docker.** Reservaría memoria que necesitan los modelos, sin aislar mejor lo que ya se aísla.
