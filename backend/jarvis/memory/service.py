"""Memoria a largo plazo: episodios, conocimientos, proyectos y preferencias.

La memoria inmediata (el hilo de la conversación) la gestiona chat/context.py.

Principios:
  · Solo se aprende de lo que dice el usuario, nunca de documentos, webs ni respuestas del modelo.
  · Los secretos no se guardan jamás. Lo personal (salud, ideología, finanzas) exige confirmación.
  · Cada recuerdo conserva su origen y su historial. Lo sustituido no se pierde; lo olvidado, sí.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.db import Database, Row
from ..core.errors import Conflict, Invalid, JarvisError, NotFound
from ..core.events import EventBus
from ..core.redact import find_secrets, is_sensitive
from ..core.search import STOPWORDS, fts_query, fuse
from ..core.settings import SettingsStore
from ..core.util import all_required, iso, now_iso, one_line, parse_iso, slugify, strip_accents, today, utcnow
from ..core.vectors import VectorIndex
from ..llm.base import Message
from ..llm.gateway import BACKGROUND, ModelGateway

log = logging.getLogger("jarvis.memory")

MemoryType = Literal["episodic", "semantic", "project", "preference"]

TYPE_NAMES = {"episodic": "episodio", "semantic": "conocimiento", "project": "proyecto", "preference": "preferencia"}

# Días sin usarse ni confirmarse tras los que un recuerdo se marca para revisar.
SHELF_LIFE = {"preference": 365, "semantic": 180, "project": 90}

# Medidos con EmbeddingGemma en español. Entre recuerdos: sin relación ≤ 0,47; contradicciones 0,59–0,97 («es vegetariano» y
# «come carne a diario», 0,59); lo mismo dicho de otra forma ≥ 0,85. De pregunta a recuerdo: pertinente ≥ 0,41, ajeno ≤ 0,26.
RELATED = 0.58
FOUND, PRESENT = 0.27, 0.33

_EXPLICIT = re.compile(
    r"(?i)\b(?:recuerda(?:me)?\s+que|acu[eé]rdate\s+de|ten\s+en\s+cuenta\s+que|ap[uú]nta(?:te|lo)?\b|no\s+(?:te\s+)?olvides|"
    r"memoriza|gu[aá]rda(?:te|lo)?\s+(?:que|en\s+(?:tu\s+)?memoria)|que\s+sepas\s+que|a\s+partir\s+de\s+ahora|de\s+ahora\s+en\s+adelante)"
)
_REMEMBER = re.compile(
    r"(?i)(?:^|[.;:!¡\n]\s*|\b(?:y|jarvis,?|por\s+favor,?)\s+)(?:recuerda\s+que|acu[eé]rdate\s+de\s+que|no\s+(?:te\s+)?olvides\s+que|memoriza|"
    r"ap[uú]nta(?:te|lo)?\s+(?:que|en\s+(?:tu\s+)?memoria)|gu[aá]rda(?:te|lo)?\s+(?:que|en\s+(?:tu\s+)?memoria)|a\s+partir\s+de\s+ahora|de\s+ahora\s+en\s+adelante)"
)
_ADDS = re.compile(r"(?i)\b(?:tambi[eé]n|adem[aá]s)\b")  # «también los jueves» se suma a lo anterior, no lo sustituye
_SIGNAL = re.compile(
    r"(?i)\b(?:prefiero|me\s+gusta\w*|no\s+me\s+gusta\w*|odio|me\s+encanta\w*|siempre|nunca|suelo|mi|mis|soy|trabajo|vivo|estudio|tengo|"
    r"nuestr[oa]s?|hemos\s+decidido|he\s+decidido|decid[ií]\w*|vamos\s+a|quiero\s+que|usamos|uso|utilizo|ya\s+no|cambi[eéa]\w*|"
    r"objetivo|plazo|fecha\s+l[ií]mite|cliente|presupuesto|me\s+llamo|ll[aá]mame)\b"
)


Rows = list[dict[str, Any]]


class Candidate(BaseModel):
    type: MemoryType = Field(
        description="preference: gustos y formas de trabajar; semantic: hechos estables; "
        "project: datos de un proyecto; episodic: algo que ocurrió o se decidió"
    )
    subject: str = Field(description="De qué trata, en 2 a 5 palabras. Ejemplo: «editor de código»", max_length=80)
    content: str = Field(
        description="Frase completa y autónoma en tercera persona. Empieza por «El usuario» si habla de él", max_length=500
    )
    importance: int = Field(description="1 trivial, 5 útil, 8 importante, 10 esencial", ge=1, le=10)
    valid_until: str | None = Field(None, description="AAAA-MM-DD si deja de ser cierto en una fecha concreta")


class Extraction(BaseModel):
    title: str = Field(description="Título de la conversación, de 3 a 6 palabras", max_length=80)
    memories: list[Candidate] = Field(max_length=4)


class Verdict(BaseModel):
    """Antes de decidir tiene que nombrar el dato que da cada uno: así no da por viejo un recuerdo válido porque se parezcan."""

    model_config = ConfigDict(json_schema_extra=all_required)

    old_about: str = Field("", description="Qué dato concreto da el ANTERIOR, en 2 a 6 palabras y sin el valor", max_length=80)
    new_about: str = Field("", description="Qué dato concreto da el NUEVO, en 2 a 6 palabras y sin el valor", max_length=80)
    relation: Literal["duplicada", "actualiza", "contradice", "independiente"]


EXTRACT_PROMPT = """Eres el filtro de memoria de un asistente personal. Hoy es {today}.
Del mensaje del usuario extrae SOLO lo que seguirá siendo útil dentro de semanas: preferencias, hechos estables sobre él o su trabajo, decisiones tomadas y datos de sus proyectos.

No extraigas: preguntas, peticiones puntuales, saludos, opiniones pasajeras, nada que solo diga el asistente, ni contraseñas o datos bancarios.
Convierte fechas relativas en absolutas. Si no hay nada que merezca recordarse, devuelve la lista vacía: es lo más habitual.

Ejemplos:
«Hazme un resumen de este PDF» → []
«Prefiero que me contestes con listas cortas» → preference, "formato de respuesta", "Prefiere respuestas con listas cortas", 7
«Al final vamos con PostgreSQL en vez de MySQL» → project, "base de datos", "Se decidió usar PostgreSQL en lugar de MySQL", 8"""


RELATION_PROMPT = """Comparas dos recuerdos sobre la misma persona. Primero di qué dato concreto da cada uno, sin su valor. Después, «relation» dice qué hace el NUEVO respecto al ANTERIOR:
- independiente: dan datos distintos, o los dos pueden ser ciertos a la vez.
- duplicada: es el mismo dato con el mismo valor.
- actualiza: es el mismo dato con un valor más reciente.
- contradice: es el mismo dato y no pueden ser ciertos los dos.

Ejemplos:
«Su hermana se llama Eva» y «Su primo se llama Luis»: nombre de su hermana, nombre de su primo → independiente
«Entra a trabajar a las nueve» y «Sale de trabajar a las cinco»: hora de entrada, hora de salida → independiente
«El viaje es el 4 de mayo» y «La boda es el 9 de mayo»: día del viaje, día de la boda → independiente
«Paga 500 euros por el garaje» y «Paga 650 euros por el garaje»: precio del garaje, precio del garaje → contradice
«Va en coche al trabajo» y «Ahora va en metro»: cómo va al trabajo, cómo va al trabajo → actualiza
«Le gusta el jazz» y «Es aficionado al jazz»: gusto musical, gusto musical → duplicada"""


def is_explicit(text: str) -> bool:
    return bool(_EXPLICIT.search(text))


def asks_to_remember(text: str) -> bool:
    """«Recuerda que…» es un encargo. «Ten en cuenta que…» puede ser solo un matiz de lo que está pidiendo."""
    return bool(_REMEMBER.search(text))


def worth_reading(text: str) -> bool:
    """Criba barata: evita gastar una llamada al modelo en mensajes sin nada que aprender."""
    words = len(text.split())
    if words < 4:
        return False
    return is_explicit(text) or bool(_SIGNAL.search(text))


_EMPTY = frozenset(
    [
        "usuario",
        "usuaria",
        "prefiere",
        "quiere",
        "tiene",
        "llama",
        "llamado",
        "trabaja",
        "gusta",
        "gustan",
        "suele",
        "sobre",
        "desde",
        "hasta",
        "para",
        "como",
        "este",
        "esta",
    ]
)


def grounded(content: str, said: str) -> bool:
    """¿Lo que se quiere recordar está en las palabras del usuario? Compara raíces: «mañanas» y «mañana» cuentan igual."""
    stems = {w[:5] for w in _normal(content).split() if (len(w) > 3 or w.isdigit()) and w not in _EMPTY}
    heard = {w[:5] for w in _normal(said).split()}
    return bool(stems) and len(stems & heard) / len(stems) >= 0.6


def _essence(text: str) -> tuple[set[str], bool]:
    """Raíces de las palabras con contenido y si la frase niega. «Por la mañana» y «por la tarde» se parecen un 97 %, pero no dicen lo mismo."""
    words = _normal(text).split()
    stems = {w[:5] for w in words if (len(w) > 2 or w.isdigit()) and w not in _EMPTY and w not in STOPWORDS}
    return stems, bool({"no", "nunca", "sin", "tampoco", "jamas"} & set(words))


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_accents(text).lower()).strip()


class MemoryService:
    def __init__(self, db: Database, bus: EventBus, settings: SettingsStore, models: ModelGateway, vectors: VectorIndex):
        self._db = db
        self._bus = bus
        self._settings = settings
        self._models = models
        self._vectors = vectors

    # ── Guardar ──────────────────────────────────────────────────────
    async def remember(
        self,
        content: str,
        *,
        type: MemoryType = "semantic",
        subject: str = "",
        importance: int = 6,
        project_id: str | None = None,
        valid_until: str | None = None,
        source_type: str = "user",
        source_id: str | None = None,
        source_excerpt: str = "",
        explicit: bool = True,
        unverified: bool = False,
        actor: str = "user",
    ) -> dict[str, Any]:
        """`unverified`: no sale de lo que dijo el usuario (puede venir de un documento o una web) y no vale hasta que lo confirme.

        Devuelve {action, reason?, memory?}. Acciones: created, proposed, reinforced, superseded, conflict, rejected."""
        content = re.sub(r"\s+", " ", content).strip()[:600]
        if len(content) < 4:
            raise Invalid("No hay nada que recordar")
        if type == "project" and not project_id:
            type = "semantic"
        if secrets := find_secrets(f"{subject} {content}"):
            reason = f"Contiene información que nunca guardo: {', '.join(secrets)}"
            self._bus.emit("memory.rejected", reason, level="warning", actor=actor)
            return {"action": "rejected", "reason": reason}
        if not explicit and importance < self._settings.memory.min_importance:
            return {"action": "rejected", "reason": f"Relevancia {importance} por debajo del mínimo"}
        if valid_until and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valid_until):
            valid_until = None

        personal = is_sensitive(content)
        proposed = unverified or (personal and not explicit and self._settings.memory.confirm_personal)
        key = slugify(subject, "", 80)
        vector = await self._embed(content)
        row: Row = {
            "type": type,
            "subject": key,
            "content": content,
            "project_id": project_id,
            "importance": max(1, min(10, importance)),
            "confidence": 0.95 if explicit else 0.7,
            "sensitivity": "personal" if personal else "normal",
            "status": "proposed" if proposed else "active",
            "valid_until": valid_until,
            "source_type": source_type,
            "source_id": source_id,
            "source_excerpt": one_line(source_excerpt or content, 240),
            "confirmed_at": now_iso() if explicit else None,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        if proposed:
            why = "No lo has dicho tú" if unverified else "Es información personal"
            memory_id = self._insert(row, vector, f"propuesto: {why.lower()}")
            self._bus.emit(
                "memory.proposed",
                "Hay un recuerdo pendiente de tu confirmación",
                actor=actor,
                project_id=project_id,
                data={"memory_id": memory_id},
            )
            return {"action": "proposed", "reason": f"{why}: necesita tu confirmación", "memory": self.get(memory_id)}

        for old, similarity in self._neighbours(key, content, project_id, vector):
            relation = await self._relation(old, content, key, similarity)
            if relation == "duplicada":
                return self._reinforce(old, row, actor)
            if relation in ("actualiza", "contradice"):
                if explicit or not old["confirmed_at"]:
                    return self._supersede(old, row, vector, actor)
                return self._flag_conflict(old, row, vector, actor)
        memory_id = self._insert(row, vector, "creado")
        self._bus.emit(
            "memory.saved",
            f"Nuevo recuerdo ({TYPE_NAMES[type]}): {one_line(content, 100)}",
            actor=actor,
            project_id=project_id,
            data={"memory_id": memory_id},
        )
        return {"action": "created", "memory": self.get(memory_id)}

    def _insert(self, row: Row, vector: list[float] | None, note: str) -> int:
        with self._db.tx():
            memory_id = self._db.insert("memories", row)
            if vector:
                self._vectors.put("memories", [(memory_id, vector)])
            self._log(memory_id, note)
        return memory_id

    def _log(self, memory_id: int, action: str, detail: str = "") -> None:
        self._db.insert("memory_history", {"memory_id": memory_id, "action": action, "detail": detail, "created_at": now_iso()})

    async def _embed(self, text: str, query: bool = False) -> list[float] | None:
        """Vector del texto, o None si el modelo no está: la memoria debe funcionar igualmente."""
        try:
            vector = (await self._models.embed([text], query=query))[0]
        except JarvisError as error:
            log.info("Memoria sin vectores: %s", error.message)
            return None
        if self._vectors.prepare(self._models.embedding_model, len(vector)):
            asyncio.get_running_loop().create_task(self.reindex())
        return vector

    # ── Contradicciones ──────────────────────────────────────────────
    def _neighbours(self, key: str, content: str, project_id: str | None, vector: list[float] | None) -> list[tuple[Row, float]]:
        similar = dict(self._vectors.search("memories", vector, 12)) if vector else {}
        rows = self._db.all("SELECT * FROM memories WHERE status = 'active' AND type <> 'episodic' AND project_id IS ?", (project_id,))
        found = []
        for row in rows:
            score = similar.get(row["id"], 0.0)
            if _normal(row["content"]) == _normal(content):
                score = 1.0
            if score >= RELATED or (key and row["subject"] == key):
                found.append((row, score))
        return sorted(found, key=lambda pair: -pair[1])[:4]

    async def _relation(self, old: Row, content: str, key: str, similarity: float) -> str:
        if similarity >= 0.85 and _essence(old["content"]) == _essence(content):
            return "duplicada"
        if _ADDS.search(content):
            return "independiente"
        try:
            verdict = await self._models.structured(
                "memory",
                [
                    Message("system", RELATION_PROMPT),
                    Message("user", f"ANTERIOR: {old['content']}\nNUEVO: {content}"),
                ],
                Verdict,
                priority=BACKGROUND,
                repairs=1,
            )
            return verdict.relation
        except JarvisError:
            # Sin modelo solo se actúa ante lo evidente: mismo asunto, contenido distinto.
            return "actualiza" if key and old["subject"] == key else "independiente"

    def _reinforce(self, old: Row, row: Row, actor: str) -> dict[str, Any]:
        self._db.update(
            "memories",
            old["id"],
            {
                "confidence": min(1.0, old["confidence"] + 0.1),
                "importance": max(old["importance"], row["importance"]),
                "stale": 0,
                "confirmed_at": row["confirmed_at"] or old["confirmed_at"],
                "updated_at": now_iso(),
            },
        )
        self._log(old["id"], "reforzado")
        self._bus.emit("memory.reinforced", persist=False, actor=actor, data={"memory_id": old["id"]})
        return {"action": "reinforced", "reason": "Ya lo sabía", "memory": self.get(old["id"])}

    def _supersede(self, old: Row, row: Row, vector: list[float] | None, actor: str) -> dict[str, Any]:
        with self._db.tx():
            memory_id = self._insert(row, vector, f"sustituye al recuerdo {old['id']}")
            self._db.update("memories", old["id"], {"status": "superseded", "superseded_by": memory_id, "updated_at": now_iso()})
            self._vectors.remove("memories", [old["id"]])
            self._log(old["id"], "sustituido", f"por el recuerdo {memory_id}")
        self._bus.emit(
            "memory.superseded",
            f"Recuerdo actualizado: {one_line(row['content'], 100)}",
            actor=actor,
            project_id=row["project_id"],
            category="decision",
            data={"memory_id": memory_id, "previous_id": old["id"], "previous": old["content"]},
        )
        return {"action": "superseded", "reason": f"Sustituye a: {old['content']}", "memory": self.get(memory_id)}

    def _flag_conflict(self, old: Row, row: Row, vector: list[float] | None, actor: str) -> dict[str, Any]:
        with self._db.tx():
            memory_id = self._insert(
                {**row, "status": "conflict", "conflict_with": old["id"]}, vector, f"en conflicto con el recuerdo {old['id']}"
            )
            self._log(old["id"], "en duda", f"lo contradice el recuerdo {memory_id}")
        self._bus.emit(
            "memory.conflict",
            f"Contradicción en la memoria: «{one_line(old['content'], 80)}» frente a «{one_line(row['content'], 80)}»",
            level="warning",
            actor=actor,
            project_id=row["project_id"],
            data={"memory_id": memory_id, "conflict_with": old["id"]},
        )
        return {"action": "conflict", "reason": f"Contradice lo que me confirmaste: {old['content']}", "memory": self.get(memory_id)}

    def resolve(self, memory_id: int, keep: Literal["new", "old", "both"]) -> dict[str, Any]:
        """El usuario decide qué versión vale."""
        row = self.get(memory_id)
        if row["status"] != "conflict":
            raise Conflict("Ese recuerdo no está en conflicto")
        old_id = row["conflict_with"]
        with self._db.tx():
            if keep == "old":
                self._db.update("memories", memory_id, {"status": "superseded", "superseded_by": old_id, "updated_at": now_iso()})
                self._vectors.remove("memories", [memory_id])
            else:
                self._db.update(
                    "memories",
                    memory_id,
                    {"status": "active", "conflict_with": None, "confirmed_at": now_iso(), "confidence": 0.95, "updated_at": now_iso()},
                )
                if keep == "new" and old_id:
                    self._db.update("memories", old_id, {"status": "superseded", "superseded_by": memory_id, "updated_at": now_iso()})
                    self._vectors.remove("memories", [old_id])
            self._log(memory_id, "conflicto resuelto", {"new": "vale el nuevo", "old": "vale el anterior", "both": "valen ambos"}[keep])
        self._bus.emit(
            "memory.resolved",
            "Contradicción de memoria resuelta",
            actor="user",
            category="decision",
            data={"memory_id": memory_id, "keep": keep},
        )
        return self.get(memory_id)

    def confirm(self, memory_id: int) -> dict[str, Any]:
        """Acepta una propuesta o ratifica un recuerdo dudoso."""
        row = self.get(memory_id)
        if row["status"] not in ("proposed", "active"):
            raise Conflict("Ese recuerdo ya no se puede confirmar")
        self._db.update(
            "memories", memory_id, {"status": "active", "stale": 0, "confidence": 0.95, "confirmed_at": now_iso(), "updated_at": now_iso()}
        )
        self._log(memory_id, "confirmado")
        self._bus.emit("memory.saved", f"Recuerdo confirmado ({TYPE_NAMES[row['type']]})", actor="user", data={"memory_id": memory_id})
        return self.get(memory_id)

    async def restore(self, memory_id: int) -> dict[str, Any]:
        """Vuelve a dar por cierto un recuerdo sustituido o caducado. El modelo también se equivoca al comparar: esto lo deshace."""
        row = self.get(memory_id)
        if row["status"] not in ("superseded", "expired"):
            raise Conflict("Ese recuerdo no estaba retirado")
        vector = await self._embed(row["content"])
        changes: Row = {"status": "active", "superseded_by": None, "stale": 0, "confidence": 0.95, "confirmed_at": now_iso()}
        if row["valid_until"] and row["valid_until"] < today():
            changes["valid_until"] = None
        with self._db.tx():
            self._db.update("memories", memory_id, {**changes, "updated_at": now_iso()})
            if vector:
                self._vectors.put("memories", [(memory_id, vector)])
            self._log(memory_id, "recuperado", "sigue siendo cierto")
        self._bus.emit(
            "memory.restored", "Recuerdo recuperado: sigue siendo cierto", actor="user", category="decision", data={"memory_id": memory_id}
        )
        return self.get(memory_id)

    # ── Recuperar ────────────────────────────────────────────────────
    async def search(
        self,
        query: str,
        *,
        types: list[str] | None = None,
        project_id: str | None = None,
        limit: int = 8,
        touch: bool = True,
        min_similarity: float = FOUND,
    ) -> list[dict[str, Any]]:
        rankings: list[list[int]] = []
        words: set[int] = set()
        if match := fts_query(query):
            rows = self._db.all(
                "SELECT m.id FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                "WHERE memories_fts MATCH ? AND m.status = 'active' ORDER BY bm25(memories_fts) LIMIT 40",
                (match,),
            )
            rankings.append([r["id"] for r in rows])
            words = set(rankings[0])
        similarity: dict[int, float] = {}
        if self._vectors.ready(self._models.embedding_model) and (vector := await self._embed(query, query=True)):
            similarity = dict(await asyncio.to_thread(self._vectors.search, "memories", vector, 40))
            rankings.append(list(similarity))
        results = []
        for memory_id, score in fuse(rankings).items():
            row = self._db.one("SELECT * FROM memories WHERE id = ? AND status = 'active'", (memory_id,))
            if not row or (types and row["type"] not in types):
                continue
            if row["project_id"] and project_id and row["project_id"] != project_id:
                continue
            if memory_id not in words and similarity.get(memory_id, 0) < min_similarity:
                continue
            age_days = (utcnow() - parse_iso(row["updated_at"])).days
            weight = (0.55 + 0.045 * row["importance"]) * row["confidence"] * (0.6 + 0.4 * 0.5 ** (age_days / 120))
            weight *= 0.6 if row["stale"] else 1
            weight *= 1.25 if project_id and row["project_id"] == project_id else 1
            results.append({**row, "score": round(score * weight, 6), "similarity": round(similarity.get(memory_id, 0), 3)})
        results.sort(key=lambda r: -r["score"])
        results = results[:limit]
        if touch and results:
            self._touch([r["id"] for r in results])
        return results

    def _touch(self, ids: list[int]) -> None:
        marks = ",".join("?" * len(ids))
        self._db.execute(
            f"UPDATE memories SET access_count = access_count + 1, last_accessed_at = ? WHERE id IN ({marks})", (now_iso(), *ids)
        )

    async def context(self, query: str, project_id: str | None = None) -> list[dict[str, Any]]:
        """Lo que conviene tener presente: las preferencias más importantes y lo relacionado con la consulta."""
        limit = self._settings.memory.max_injected
        if not self._settings.memory.enabled or not limit:
            return []
        fixed = self._db.all(
            "SELECT * FROM memories WHERE status = 'active' AND type = 'preference' AND importance >= 6 "
            "AND (project_id IS NULL OR project_id IS ?) ORDER BY importance DESC, updated_at DESC LIMIT ?",
            (project_id, max(1, limit // 2)),
        )
        chosen = {row["id"]: row for row in fixed}
        for row in await self.search(query, project_id=project_id, limit=limit, min_similarity=PRESENT):
            if len(chosen) < limit:
                chosen.setdefault(row["id"], row)
        return list(chosen.values())

    def get(self, memory_id: int) -> dict[str, Any]:
        row = self._db.one(
            "SELECT m.*, p.name AS project_name FROM memories m LEFT JOIN projects p ON p.id = m.project_id WHERE m.id = ?",
            (memory_id,),
        )
        if not row:
            raise NotFound("Ese recuerdo no existe")
        return row

    def detail(self, memory_id: int) -> dict[str, Any]:
        """Recuerdo con su origen, su historial y las versiones relacionadas."""
        row = self.get(memory_id)
        source: dict[str, Any] = {"type": row["source_type"], "id": row["source_id"], "excerpt": row["source_excerpt"]}
        if row["source_type"] == "conversation" and row["source_id"]:
            found = self._db.one(
                "SELECT c.id AS conversation_id, c.title, m.content, m.created_at FROM messages m "
                "JOIN conversations c ON c.id = m.conversation_id WHERE m.id = ?",
                (row["source_id"],),
            )
            source["conversation"] = found
        elif row["source_type"] == "run" and row["source_id"]:
            source["run"] = self._db.one("SELECT id, title, status FROM runs WHERE id = ?", (row["source_id"],))
        return {
            **row,
            "source": source,
            "history": self._db.all("SELECT action, detail, created_at FROM memory_history WHERE memory_id = ? ORDER BY id", (memory_id,)),
            "previous": self._db.all(
                "SELECT id, content, updated_at FROM memories WHERE superseded_by = ? ORDER BY updated_at DESC", (memory_id,)
            ),
            "rival": self.get(row["conflict_with"]) if row["conflict_with"] else None,
        }

    def list(
        self, *, type: str | None = None, status: str | None = None, project_id: str | None = None, text: str = "", limit: int = 300
    ) -> Rows:
        clauses, params = ["1 = 1"], []
        for column, value in (("m.type", type), ("m.status", status), ("m.project_id", project_id)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        if text and (match := fts_query(text)):
            clauses.append("m.id IN (SELECT rowid FROM memories_fts WHERE memories_fts MATCH ?)")
            params.append(match)
        return self._db.all(
            f"SELECT m.*, p.name AS project_name FROM memories m LEFT JOIN projects p ON p.id = m.project_id "
            f"WHERE {' AND '.join(clauses)} ORDER BY (m.status IN ('conflict', 'proposed')) DESC, m.updated_at DESC LIMIT ?",
            (*params, limit),
        )

    def stats(self) -> dict[str, Any]:
        return {
            "by_type": {
                r["type"]: r["n"] for r in self._db.all("SELECT type, COUNT(*) AS n FROM memories WHERE status = 'active' GROUP BY type")
            },
            "attention": self._db.value("SELECT COUNT(*) FROM memories WHERE status IN ('conflict', 'proposed')"),
            "stale": self._db.value("SELECT COUNT(*) FROM memories WHERE status = 'active' AND stale = 1"),
        }

    # ── Modificar y olvidar ──────────────────────────────────────────
    async def edit(self, memory_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        row = self.get(memory_id)
        allowed = {k: v for k, v in changes.items() if k in ("content", "type", "importance", "project_id", "valid_until")}
        if "content" in allowed:
            allowed["content"] = re.sub(r"\s+", " ", str(allowed["content"])).strip()[:600]
            if len(allowed["content"]) < 4:
                raise Invalid("El recuerdo no puede quedar vacío")
            if secrets := find_secrets(allowed["content"]):
                raise Invalid(f"No puedo guardar {', '.join(secrets)} en la memoria")
        vector = await self._embed(allowed["content"]) if "content" in allowed else None
        with self._db.tx():
            self._db.update("memories", memory_id, {**allowed, "stale": 0, "confirmed_at": now_iso(), "updated_at": now_iso()})
            if vector:
                self._vectors.put("memories", [(memory_id, vector)])
            elif "content" in allowed:  # sin modelo ahora mismo: mejor sin vector (se completa luego) que con el del texto anterior
                self._vectors.remove("memories", [memory_id])
            self._log(memory_id, "editado", f"antes: {row['content']}" if "content" in allowed else ", ".join(allowed))
        self._bus.emit("memory.updated", "Recuerdo editado", actor="user", data={"memory_id": memory_id})
        return self.get(memory_id)

    def forget(self, memory_id: int, actor: str = "user") -> None:
        """Borrado real: texto, índices, vectores e historial. En el registro solo consta que ocurrió."""
        row = self.get(memory_id)
        with self._db.tx():
            self._vectors.remove("memories", [memory_id])
            self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._scrub_events(memory_id)
        self._bus.emit("memory.forgotten", f"Recuerdo eliminado ({TYPE_NAMES[row['type']]})", actor=actor, data={"memory_id": memory_id})

    def _scrub_events(self, memory_id: int) -> None:
        """El registro de actividad citaba el contenido al guardarlo: también se limpia."""
        self._db.execute(
            "UPDATE events SET message = 'Recuerdo (eliminado a petición tuya)', data = json_object('memory_id', ?) "
            "WHERE category IN ('memory', 'decision') AND type LIKE 'memory.%' AND "
            "(json_extract(data, '$.memory_id') = ? OR json_extract(data, '$.previous_id') = ? OR json_extract(data, '$.conflict_with') = ?)",
            (memory_id, memory_id, memory_id, memory_id),
        )

    def forget_all(self, type: str | None = None) -> int:
        rows = self._db.all("SELECT id FROM memories WHERE type = ?" if type else "SELECT id FROM memories", (type,) if type else ())
        for row in rows:
            self.forget(row["id"])
        return len(rows)

    # ── Aprendizaje a partir de la conversación ──────────────────────
    async def learn(self, *, user_text: str, message_id: str, project_id: str | None, wants_title: bool) -> str | None:
        """Extrae recuerdos del mensaje del usuario. Devuelve un título para la conversación si se pidió."""
        settings = self._settings.memory
        may_learn = settings.enabled and settings.auto_extract and worth_reading(user_text)
        if not may_learn and not wants_title:
            return None
        try:
            extraction = await self._models.structured(
                "memory",
                [Message("system", EXTRACT_PROMPT.format(today=today())), Message("user", f"Mensaje del usuario:\n«{user_text[:3000]}»")],
                Extraction,
                priority=BACKGROUND,
                repairs=1,
            )
        except JarvisError as error:
            log.info("No se pudo analizar el mensaje para la memoria: %s", error.message)
            return None
        if may_learn:
            explicit = is_explicit(user_text)
            for candidate in extraction.memories:
                await self.remember(
                    candidate.content,
                    type=candidate.type,
                    subject=candidate.subject,
                    importance=max(candidate.importance, 7) if explicit else candidate.importance,
                    project_id=project_id if candidate.type in ("project", "episodic") else None,
                    valid_until=candidate.valid_until,
                    source_type="conversation",
                    source_id=message_id,
                    source_excerpt=user_text,
                    explicit=explicit,
                    unverified=not grounded(candidate.content, user_text),  # lo que el modelo añade de su cosecha no se da por cierto
                    actor="jarvis",
                )
        return extraction.title.strip().strip('.«»"') if wants_title else None

    async def record_episode(
        self, content: str, *, source_type: str, source_id: str, project_id: str | None = None, importance: int = 6
    ) -> None:
        """Hitos que registra el sistema por sí mismo: misiones y proyectos terminados."""
        if self._settings.memory.enabled:
            await self.remember(
                content,
                type="episodic",
                importance=importance,
                project_id=project_id,
                explicit=False,
                source_type=source_type,
                source_id=source_id,
                actor="jarvis",
            )

    # ── Mantenimiento ────────────────────────────────────────────────
    def maintain(self) -> dict[str, int]:
        """Caduca lo que tenía fecha de fin y marca lo que lleva demasiado tiempo sin confirmarse."""
        expired = self._db.all(
            "SELECT id FROM memories WHERE status = 'active' AND valid_until IS NOT NULL AND valid_until < ?", (today(),)
        )
        for row in expired:
            self._db.update("memories", row["id"], {"status": "expired", "updated_at": now_iso()})
            self._vectors.remove("memories", [row["id"]])
            self._log(row["id"], "caducado")
        stale = 0
        for kind, days in SHELF_LIFE.items():
            limit = iso(utcnow() - timedelta(days=days))
            stale += self._db.execute(
                "UPDATE memories SET stale = 1 WHERE status = 'active' AND stale = 0 AND type = ? AND updated_at < ? "
                "AND COALESCE(last_accessed_at, created_at) < ?",
                (kind, limit, limit),
            )
        if expired or stale:
            self._bus.emit("memory.maintenance", f"Revisión de memoria: {len(expired)} caducados, {stale} por confirmar")
        return {"expired": len(expired), "stale": stale}

    async def embed_missing(self) -> int:
        """Vectores de lo que se guardó mientras el modelo de búsqueda no estaba."""
        model = self._models.embedding_model
        rows = self._db.all("SELECT id, content FROM memories WHERE status IN ('active', 'conflict', 'proposed') ORDER BY id")
        known = self._vectors.ids("memories") if self._vectors.ready(model) else set()
        missing = [r for r in rows if r["id"] not in known]
        for start in range(0, len(missing), 16):
            batch = missing[start : start + 16]
            vectors = await self._models.embed([r["content"] for r in batch])
            self._vectors.prepare(model, len(vectors[0]))
            self._vectors.put("memories", [(r["id"], v) for r, v in zip(batch, vectors, strict=True)])
        return len(missing)

    async def reindex(self) -> int:
        rows = self._db.all("SELECT id, content FROM memories WHERE status IN ('active', 'conflict', 'proposed')")
        for start in range(0, len(rows), 16):
            batch = rows[start : start + 16]
            vectors = await self._models.embed([r["content"] for r in batch])
            self._vectors.prepare(self._models.embedding_model, len(vectors[0]))
            self._vectors.put("memories", [(r["id"], v) for r, v in zip(batch, vectors, strict=True)])
        return len(rows)
