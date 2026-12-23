"""Memoria inmediata: qué parte de la conversación y qué contexto extra lee el modelo en cada turno.

El principio (instrucciones e historial) se mantiene idéntico entre turnos para que el modelo reutilice su caché;
lo que cambia (hora, recuerdos, documentos) viaja pegado al último mensaje.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from ..automations.graph import Node, clock, describe, upcoming
from ..core.errors import JarvisError
from ..core.util import WEEKDAYS, clip, estimate_tokens, human_day, loads, local_now, one_line
from ..core.when import changes_reminder, reminder_text, trigger, understand
from ..knowledge.service import cite
from ..llm.base import Message
from ..memory.service import asks_to_remember

if TYPE_CHECKING:
    from ..core.services import Services
    from ..tools.registry import SourceRegistry

INLINE_DOCUMENT = 7000  # caracteres: por debajo, el adjunto se lee entero; por encima, se busca en él


@dataclass
class Turn:
    messages: list[Message]
    memories: list[dict[str, Any]] = field(default_factory=list)
    older: list[dict[str, Any]] = field(default_factory=list)  # lo que ya no cabe y conviene resumir


def _project_brief(services: Services, project_id: str) -> str:
    project, health = services.projects.get(project_id), services.projects.health(project_id)
    s = health["summary"]
    lines = [
        f"Proyecto de esta conversación: {project['name']} (id={project_id}, {health['state']}): {s['done']}/{s['total']} tareas hechas, "
        f"{s['overdue']} vencidas, fecha límite {project['due_date'] or 'sin fijar'}"
    ]
    if health["problems"]:
        lines.append("Problemas: " + "; ".join(one_line(p, 120) for p in health["problems"][:4]))
    return "\n".join(lines)


def _attachments(services: Services, documents: list[dict[str, Any]], sources: SourceRegistry, staged: dict[str, str]) -> str:
    parts = []
    for document in documents:
        where = f" Copia en el espacio de trabajo: {staged[document['id']]}." if document["id"] in staged else ""
        if document["status"] == "error":
            parts.append(f"«{document['filename']}» no se pudo leer: {document['error']}.{where}")
            continue
        chunks = services.knowledge.chunks(document["id"], 0, 60)
        text = "\n".join(c["text"] for c in chunks)
        first = chunks[0] if chunks else {"seq": 0, "page": None, "text": ""}
        number = sources.add(
            "document",
            document["id"],
            document["title"],
            str(first["text"]),
            document_id=document["id"],
            page=first["page"],
            seq=first["seq"],
        )
        if len(text) <= INLINE_DOCUMENT and document["chunks"] <= 60:
            parts.append(f"[{number}] Documento adjunto completo «{document['filename']}».{where}\n{text}")
        else:
            parts.append(
                f"[{number}] Documento adjunto «{document['filename']}» ({document['pages'] or '?'} páginas, {document['chunks']} fragmentos).{where} "
                f'Es largo: usa knowledge_search con document="{document["title"]}" para buscar en él. Empieza así:\n{clip(text, 1500)}'
            )
    return "\n\n".join(parts)


def _week() -> str:
    """Los próximos días con su fecha: un modelo pequeño se equivoca al contarlos."""
    now = local_now()
    days = [now + timedelta(days=n) for n in range(8)]
    names = ["hoy", "mañana", "pasado mañana", *("" for _ in range(5))]
    return ", ".join(f"{name + ' ' if name else ''}{WEEKDAYS[d.weekday()]} {d:%Y-%m-%d}" for name, d in zip(names, days, strict=True))


def _reminder(request: str) -> str:
    """Cuándo lo quiere ya va calculado: el modelo solo tiene que copiarlo."""
    said, start = understand(request, local_now()), "El usuario te pide un recordatorio"
    if said is None:
        return f"{start}: créalo con reminder_create y confírmale el día y la hora. Si pide varios avisos, uno por cada uno. Fechas: {_week()}."
    if said.problem:
        return f"{start}, pero así no se puede. {said.problem}. Díselo y propón lo más parecido, sin crear nada."
    if not said.complete:
        day = f" para el {human_day(clock(said.date + 'T00:00'))}" if said.date else ""
        return f"{start}{day}, pero no ha dicho {said.missing}: pregúntaselo, sin crear nada todavía."
    try:
        kind, config = trigger(said, local_now())
    except JarvisError as error:
        return f"{start}, pero no se puede crear. {error.message}. Díselo."
    if kind == "trigger.schedule" and not upcoming(config):
        return f"{start}, pero con ese final no llegaría a sonar ninguna vez. Díselo y pregúntale hasta cuándo, sin crear nada."
    when = describe(Node(id="n1", type=kind, config=config))
    return f"{start} para {when}. Créalo ahora, en una sola llamada, con reminder_create: {said.arguments()}. Después confírmale el día y la hora."


def nudges(text: str, tools: Sequence[str], before: Sequence[dict[str, Any]] = (), closed: str = "") -> list[str]:
    """Lo que un modelo pequeño pasa por alto si no se le dice justo en ese momento.
    `before`: los últimos mensajes. `closed`: por qué ahora no puede guardar recuerdos, si no puede."""
    talk = [*before, {"role": "user", "content": text}]
    if "reminder_create" in tools and (request := reminder_text(talk)):
        return [_reminder(request)]
    if "reminder_cancel" in tools and changes_reminder(talk):
        return [
            "El usuario cambia el recordatorio que acabas de crear. Quita el de antes con reminder_cancel y crea el nuevo con reminder_create."
        ]
    if closed and asks_to_remember(text):
        return [f"El usuario te pide que recuerdes algo, pero no puedes guardarlo: {closed}. Díselo y no le prometas que lo recordarás."]
    if "memory_save" in tools and asks_to_remember(text):
        return ["El usuario te pide que recuerdes algo: guárdalo ahora con memory_save y después confírmaselo en una frase."]
    return []


async def _related(services: Services, text: str) -> str:
    """Pista barata para que el modelo sepa que hay documentos sobre el tema. La lectura la decide él."""
    if len(text) < 12:
        return ""
    hits = await services.knowledge.search(text, limit=3)
    strong = [h for h in hits if h["similarity"] >= 0.3]  # medido: una pregunta ajena a los documentos no pasa de 0,22
    if not strong:
        return ""
    titles = "; ".join(dict.fromkeys(cite(h) for h in strong))
    return f"Documentos del usuario que podrían tratar de esto: {titles}. Si la pregunta va de ellos, consulta knowledge_search antes de responder."


async def build(
    services: Services,
    conversation: dict[str, Any],
    history: list[dict[str, Any]],
    user: dict[str, Any],
    *,
    system: str,
    documents: list[dict[str, Any]],
    staged: dict[str, str],
    sources: SourceRegistry,
    room: int,
    tools: Sequence[str],
    extra: str = "",
) -> Turn:
    """`room` son los tokens disponibles para historial y contexto."""
    text = user["content"]
    memories = [] if conversation["private"] else await services.memory.context(text, conversation["project_id"])
    now = local_now()
    closed = "" if services.settings.memory.enabled else "la memoria está apagada en Settings"
    if conversation["private"]:
        closed = "esta conversación es privada"
    context = [f"Hora: {now:%H:%M}.", *nudges(text, tools, history[-4:], closed)]
    if extra:
        context.append(extra)
    if memories:
        context.append("Lo que recuerdas del usuario (úsalo solo si viene al caso):\n" + "\n".join(f"- {m['content']}" for m in memories))
    if conversation["project_id"]:
        context.append(_project_brief(services, conversation["project_id"]))
    if documents:
        context.append(_attachments(services, documents, sources, staged))
    elif "knowledge_search" in tools and (hint := await _related(services, text)):
        context.append(hint)
    final = Message("user", f"<contexto>\n{chr(10).join(context)}\n</contexto>\n\n{text}")

    opening = system
    if conversation["summary"]:
        opening += f"\n\nResumen de la parte anterior de esta conversación:\n{conversation['summary']}"
    budget = room - estimate_tokens(opening) - estimate_tokens(final.content)
    recent: list[Message] = []
    older: list[dict[str, Any]] = []
    for index, message in enumerate(reversed(history)):
        content = message["content"]
        if message["role"] == "user" and (names := [a["filename"] for a in loads(message["meta"], {}).get("attachments", [])]):
            content = f"[Adjuntó: {', '.join(names)}]\n{content}"
        cost = estimate_tokens(content) + 6
        if budget - cost < 0 and index >= 2:
            older = history[: len(history) - index]
            break
        if cost > max(400, budget):
            content = clip(content, max(1200, budget * 3))
            cost = estimate_tokens(content)
        budget -= cost
        recent.append(Message(message["role"], content))
    recent.reverse()
    while recent and recent[0].role == "assistant":
        recent.pop(0)
    return Turn([Message("system", opening), *recent, final], memories, older)
