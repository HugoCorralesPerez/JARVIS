# Estado del proyecto

Actualizado el 23 de diciembre de 2026. Aquí solo figura como hecho lo que se ha probado.

**Fase actual:** versión 0.1.0 entregada. El producto funciona.

## Qué funciona, por fases

| Fase | Funciona y está probado | Falta o limita |
|---|---|---|
| 0 · Arquitectura | Investigación y diseño justificados en [ARCHITECTURE.md](docs/ARCHITECTURE.md) | — |
| 1 · Cerebro | Chat con herramientas y citas, memoria con contradicciones y olvido real, búsqueda en documentos por palabras y significado | Los PDF escaneados y las imágenes no se leen |
| 2 · Agentes | Siete agentes, dependencias, auditoría punto por punto, correcciones y continuación tras un corte. Una misión real completa: 53 segundos, informe con las cifras exactas | Con un modelo de 4B conviene pedir cosas concretas; el texto puede llevar alguna errata |
| 3 · Herramientas | 34 herramientas, cinco niveles de permiso, código aislado sin red | — |
| 4 · Automatizaciones | Recordatorios desde el chat, horarios, sucesos, condiciones, reintentos, constructor visual | Solo se ejecutan con JARVIS abierto; un aviso atrasado llega al abrirlo |
| 5 · Proyectos | Kanban, lista, calendario, cronograma, panel, y de una frase a un plan | Los plazos no pasan al Calendario del Mac |
| 6 · Interfaz | Ocho secciones, con las mismas pruebas en Google Chrome y en el motor de Safari | No se ha probado en Firefox |
| 7 · Modelos | Ollama dentro del proyecto, modelo por agente, límites y métricas | El modelo de 9B no mejora al de 4B en este Mac: queda instalado como opción. El conector de modelos externos está apagado y solo se ha probado con un servidor simulado |
| 8 · Voz | Dictado con Whisper y lectura con las voces de macOS, siempre a petición | Sin escucha permanente, a propósito |
| 9 · Autonomía | Planificar, ejecutar, auditar, corregir, pausar, reanudar y cancelar, con límites y sin saltarse permisos. El ejemplo del encargo (investigar, programar un prototipo, probarlo e informar) terminó entero con el modelo real: 11 minutos de trabajo y un prototipo que pasa sus 19 pruebas | Hizo una pausa en el límite de tokens, que desde entonces es más alto. Sin internet, la investigación sale de lo que recuerda el modelo, y lo dice. El prototipo usa Python aunque el informe recomiende otra tecnología: es lo que se puede probar aquí |
| 10 · Pruebas | Ver [TESTING.md](docs/TESTING.md) | Los modelos reales no responden siempre igual: sus pruebas pueden fallar alguna vez |
| 11 · Documentación | Los once documentos pedidos, más la referencia de herramientas | — |

## Limitaciones conocidas

- **Internet está apagado de fábrica.** Encendido, cada consulta pide permiso. Las cinco fuentes públicas se han consultado de verdad; arXiv limita a ratos las consultas y JARVIS te lo dice. No se ha probado con un SearXNG propio.
- **Los recordatorios suenan con JARVIS abierto.** Si estaba cerrado, llegan al abrirlo y dicen para cuándo eran. Cuando una frase mezcla varios avisos distintos, la interpreta el modelo: conviene leer la confirmación. No se puede pedir «cada dos días» ni saltarse festivos.
- **Memoria del modelo de 4B:** al comparar dos recuerdos acierta 43 de 47 casos. Si da uno por viejo sin motivo, en Knowledge → Memoria está «Sigue siendo cierto».
- **Los datos no van cifrados** en `data/` ni en las copias. Activa FileVault.
- **JARVIS no arranca solo con el Mac:** habría que tocar archivos fuera del proyecto. Se explica en [INSTALLATION.md](docs/INSTALLATION.md).

## Decisiones técnicas

| Decisión | Motivo |
|---|---|
| Una sola base de datos SQLite | Conversaciones, memoria, vectores y registro en un archivo que se copia y se borra de una vez |
| Orquestador propio, sin LangGraph | Hacía falta continuar tras un apagón y esperar permisos durante horas |
| Aislamiento de macOS, sin Docker | Docker reservaría memoria que necesitan los modelos |
| Versiones GGUF de Qwen 3.5 | Las etiquetas por defecto de Ollama bajan variantes más pesadas |
| El programa comprueba, el modelo opina | Archivos, cifras y permisos se verifican sin depender del modelo |

## Próximos pasos

1. Repetir la misión de ejemplo del encargo sin ninguna pausa, con los límites nuevos.
2. Decidir con encargos completos si el modelo de 9B compensa para el Programador. Hasta ahora los dos resuelven bien los tres encargos de prueba y el de 4B tarda menos ([resultados](docs/AGENTS.md#modelos)).
3. Repetir, tras los últimos cambios en las misiones, las pruebas de navegador (Chrome y motor de Safari) y las de modelos reales. Las del servidor y las piezas de la interfaz están al día y en verde.
4. Borrar `qwen3:0.6b` (0,5 GB), que solo se bajó para pruebas.
5. Lo demás, en [ROADMAP.md](ROADMAP.md).

## Para continuar en otra sesión

```bash
./jarvis test --interfaz
```

Si está en verde, se puede seguir desde «Próximos pasos». El historial local de Git guarda cada etapa; nada se ha subido a internet. Las reglas del proyecto siguen vigentes: todo en local, nada de pago, nada fuera de esta carpeta.
