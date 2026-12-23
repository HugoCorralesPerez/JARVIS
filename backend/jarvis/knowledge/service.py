"""Base de conocimiento: importa, indexa y recupera documentos citando siempre su origen."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import re
import shutil
from pathlib import Path
from typing import Any

from ..core.awake import Awake
from ..core.config import Config
from ..core.db import Database, Row
from ..core.errors import Invalid, JarvisError, NotFound
from ..core.events import CHAIN, EventBus
from ..core.search import fts_query, fuse
from ..core.util import amount, dumps, new_id, now_iso, one_line
from ..core.vectors import VectorIndex
from ..llm.gateway import ModelGateway
from .chunking import split
from .parsers import SUPPORTED, extract

log = logging.getLogger("jarvis.knowledge")

MAX_SIZE = 100 * 1024**2
ALIKE = 0.23  # medido con EmbeddingGemma: una consulta ajena no pasa de 0,22; una pertinente ronda 0,40 y baja hasta 0,25
BATCH = 16


Rows = list[dict[str, Any]]


def clean_folder(value: str) -> str:
    """«Contratos/2026»: sin barras sobrantes, sin «..» y con un máximo razonable de niveles."""
    parts = [re.sub(r"\s+", " ", p).strip() for p in value.replace("\\", "/").split("/")]
    return "/".join(p[:60] for p in parts if p and p not in (".", ".."))[:240]


def safe_filename(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f:/\\]", "_", name).strip(". ") or "documento"
    stem, dot, suffix = name.rpartition(".")
    return f"{stem[:120]}.{suffix[:12]}" if dot and stem else name[:120]


class KnowledgeService:
    def __init__(self, config: Config, db: Database, bus: EventBus, models: ModelGateway, vectors: VectorIndex, awake: Awake):
        self._config = config
        self._db = db
        self._bus = bus
        self._models = models
        self._vectors = vectors
        self._awake = awake
        self._queue: asyncio.Queue[tuple[str, tuple[str, ...]]] = asyncio.Queue()
        self._inbox_seen: dict[Path, tuple[int, float]] = {}

    # ── Importación ──────────────────────────────────────────────────
    def add(
        self,
        filename: str,
        content: bytes,
        *,
        folder: str = "",
        project_id: str | None = None,
        conversation_id: str | None = None,
        origin: str = "upload",
        title: str = "",
        actor: str = "user",
    ) -> dict[str, Any]:
        filename = safe_filename(filename)
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED:
            raise Invalid(
                f"No sé leer archivos «{suffix or 'sin extensión'}»", code="unsupported_format", details={"supported": sorted(SUPPORTED)}
            )
        if not content:
            raise Invalid("El archivo está vacío")
        if len(content) > MAX_SIZE:
            raise Invalid(f"El archivo supera {MAX_SIZE // 1024**2} MB")
        digest = hashlib.sha256(content).hexdigest()
        folder = clean_folder(folder)
        duplicate = self._db.one(
            "SELECT id FROM documents WHERE sha256 = ? AND project_id IS ? AND folder = ? AND status <> 'error'",
            (digest, project_id, folder),
        )
        if duplicate:
            return {**self.get(duplicate["id"]), "duplicate": True}
        document_id = new_id("doc")
        directory = self._config.documents_dir / document_id
        directory.mkdir(parents=True)
        (directory / filename).write_bytes(content)
        now = now_iso()
        self._db.insert(
            "documents",
            {
                "id": document_id,
                "title": title or Path(filename).stem,
                "filename": filename,
                "folder": folder,
                "project_id": project_id,
                "conversation_id": conversation_id,
                "origin": origin,
                "mime": mimetypes.guess_type(filename)[0] or "application/octet-stream",
                "size": len(content),
                "sha256": digest,
                "path": f"{document_id}/{filename}",
                "status": "queued",
                "created_at": now,
                "updated_at": now,
            },
        )
        document = self.get(document_id)
        self._bus.emit(
            "document.added",
            f"Documento añadido: {document['title']}",
            actor=actor,
            project_id=project_id,
            data={"document": self._brief(document)},
        )
        self._enqueue(document_id)
        return document

    def _enqueue(self, document_id: str) -> None:
        self._queue.put_nowait((document_id, CHAIN.get()))

    @staticmethod
    def _brief(document: Row) -> dict[str, Any]:
        return {k: document[k] for k in ("id", "title", "filename", "folder", "project_id", "origin", "status", "pages")}

    # ── Indexación ───────────────────────────────────────────────────
    async def worker(self) -> None:
        """Indexa de uno en uno. Al arrancar retoma lo que quedó a medias."""
        for row in self._db.all("SELECT id FROM documents WHERE status IN ('queued', 'indexing') ORDER BY created_at"):
            self._enqueue(row["id"])
        while True:
            document_id, chain = await self._queue.get()
            CHAIN.set(chain)
            try:
                with self._awake.during("documentos"):
                    await self.index(document_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Fallo al indexar %s", document_id)
            finally:
                self._queue.task_done()

    async def index(self, document_id: str) -> dict[str, Any]:
        document = self.get(document_id)
        self._set(document_id, status="indexing", error=None)
        try:
            parsed = await extract(self.file(document_id))
            chunks = await asyncio.to_thread(split, parsed.sections)
        except JarvisError as error:
            self._set(document_id, status="error", error=error.message)
            self._bus.emit(
                "document.failed",
                f"No se pudo leer «{document['title']}»: {error.message}",
                level="error",
                project_id=document["project_id"],
                data={"document": self._brief(self.get(document_id))},
            )
            return self.get(document_id)
        with self._db.tx():
            self._drop_chunks(document_id)
            for seq, chunk in enumerate(chunks):
                self._db.insert(
                    "chunks",
                    {"document_id": document_id, "seq": seq, "text": chunk.text, "heading": chunk.heading[:300], "page": chunk.page},
                )
            self._set(document_id, pages=parsed.pages, chars=parsed.chars)
        warnings = list(parsed.warnings)
        if not chunks:
            self._set(document_id, status="error", error=warnings[0] if warnings else "No contiene texto")
            self._bus.emit(
                "document.failed",
                f"«{document['title']}» no tiene texto que indexar",
                level="warning",
                project_id=document["project_id"],
                data={"document": self._brief(self.get(document_id))},
            )
            return self.get(document_id)
        try:
            await self.embed_pending(document_id)
            status = "ready"
        except JarvisError as error:
            status = "partial"
            warnings.append(f"Solo búsqueda por palabras: {error.message}")
        self._set(document_id, status=status, error=" · ".join(warnings) or None)
        final = self.get(document_id)
        self._bus.emit(
            "document.indexed",
            f"Documento listo: {final['title']} ({amount(len(chunks), 'fragmento')})",
            level="info" if status == "ready" else "warning",
            project_id=final["project_id"],
            data={"document": self._brief(final), "chunks": len(chunks), "first": not document["chars"]},
        )
        return final

    async def embed_pending(self, document_id: str | None = None) -> int:
        """Calcula los vectores que falten (de un documento o de todos)."""
        condition, params = ("AND document_id = ?", (document_id,)) if document_id else ("", ())
        total = 0
        while rows := self._db.all(
            f"SELECT id, text, heading FROM chunks WHERE embedded = 0 {condition} ORDER BY id LIMIT {BATCH}", params
        ):
            vectors = await self._models.embed([f"{r['heading']}\n{r['text']}" if r["heading"] else r["text"] for r in rows])
            from_scratch = self._vectors.prepare(self._embedding_model, len(vectors[0]))
            with self._db.tx():
                self._vectors.put("chunks", [(r["id"], v) for r, v in zip(rows, vectors, strict=True)])
                marks = ",".join("?" * len(rows))
                self._db.execute(f"UPDATE chunks SET embedded = 1 WHERE id IN ({marks})", [r["id"] for r in rows])
            if from_scratch:
                self._bus.emit("knowledge.reindex", "Cambió el modelo de búsqueda: se recalcula el índice")
            total += len(rows)
        return total

    async def finish_partial(self) -> int:
        """Completa los documentos que esperaban al modelo de búsqueda, y los recalcula todos si has elegido otro."""
        if self._vectors.model and not self._vectors.ready(self._embedding_model):
            self._db.execute("UPDATE chunks SET embedded = 0")
        done = 0
        for row in self._db.all("SELECT DISTINCT document_id AS id FROM chunks WHERE embedded = 0"):
            document = self.get(row["id"])
            if document["status"] in ("queued", "indexing"):
                continue
            await self.embed_pending(row["id"])
            if document["status"] == "partial":
                self._set(row["id"], status="ready", error=None)
                self._bus.emit("document.updated", persist=False, data={"document_id": row["id"]})
            done += 1
        return done

    @property
    def _embedding_model(self) -> str:
        return self._models.embedding_model

    def _drop_chunks(self, document_id: str) -> None:
        ids = [r["id"] for r in self._db.all("SELECT id FROM chunks WHERE document_id = ?", (document_id,))]
        self._vectors.remove("chunks", ids)
        self._db.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))

    # ── Búsqueda ─────────────────────────────────────────────────────
    async def search(
        self,
        query: str,
        *,
        limit: int = 6,
        project_id: str | None = None,
        folder: str | None = None,
        document_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Combina coincidencia de palabras y cercanía de significado. Sin modelo, sigue funcionando la primera."""
        clauses, params = ["d.status IN ('ready', 'partial')"], []
        if project_id:
            clauses.append("d.project_id = ?")
            params.append(project_id)
        if folder:
            clauses.append("(d.folder = ? OR d.folder LIKE ? ESCAPE '\\')")
            escaped = folder.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            params += [folder, f"{escaped}/%"]
        if document_ids:
            clauses.append("d.id IN (SELECT value FROM json_each(?))")
            params.append(dumps(document_ids))
        scope = " AND ".join(clauses)
        filtered = len(clauses) > 1

        rankings: list[list[int]] = []
        similarity: dict[int, float] = {}
        words: set[int] = set()
        if match := fts_query(query):
            rows = self._db.all(
                f"SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id = f.rowid JOIN documents d ON d.id = c.document_id "
                f"WHERE chunks_fts MATCH ? AND {scope} ORDER BY bm25(chunks_fts, 1.0, 2.0) LIMIT 40",
                (match, *params),
            )
            rankings.append([r["id"] for r in rows])
            words = {r["id"] for r in rows}
        if self._vectors.ready(self._embedding_model):
            try:
                vector = (await self._models.embed([query], query=True))[0]
                allowed = (
                    [
                        r["id"]
                        for r in self._db.all(f"SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id WHERE {scope}", params)
                    ]
                    if filtered
                    else None
                )
                near = await asyncio.to_thread(self._vectors.search, "chunks", vector, 40, allowed)
                similarity = dict(near)
                rankings.append([i for i, _ in near])
            except JarvisError as error:
                log.warning("Búsqueda solo por palabras: %s", error.message)

        ranked = sorted(fuse(rankings).items(), key=lambda kv: -kv[1])
        hits = []
        for chunk_id, score in ranked:
            # Un vecino vectorial siempre existe; sin palabras en común se exige parecido real.
            if chunk_id not in words and similarity.get(chunk_id, 0) < ALIKE:
                continue
            row = self._db.one(
                "SELECT c.id AS chunk_id, c.seq, c.text, c.heading, c.page, d.id AS document_id, d.title, d.filename, "
                "d.folder, d.project_id, d.status FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = ?",
                (chunk_id,),
            )
            if row and row.pop("status") in ("ready", "partial"):
                hits.append(
                    {
                        **row,
                        "score": round(score, 5),
                        "similarity": round(similarity.get(chunk_id, 0), 3),
                        "match": "ambas"
                        if chunk_id in words and similarity.get(chunk_id, 0) >= ALIKE
                        else "palabras"
                        if chunk_id in words
                        else "significado",
                    }
                )
            if len(hits) >= limit:
                break
        return hits

    # ── Consulta y mantenimiento ─────────────────────────────────────
    def get(self, document_id: str) -> dict[str, Any]:
        row = self._db.one(
            "SELECT d.*, (SELECT COUNT(*) FROM chunks WHERE document_id = d.id) AS chunks FROM documents d WHERE d.id = ?",
            (document_id,),
        )
        if not row:
            raise NotFound("Ese documento no existe")
        return row

    def find(self, reference: str) -> dict[str, Any]:
        """Por identificador, nombre de archivo o parte del título (así lo nombran los agentes)."""
        row = self._db.one("SELECT id FROM documents WHERE id = ? OR filename = ?", (reference, reference)) or self._db.one(
            "SELECT id FROM documents WHERE instr(lower(title), lower(?)) > 0 ORDER BY updated_at DESC LIMIT 1", (reference,)
        )
        if not row:
            raise NotFound(f"No hay ningún documento que se llame «{reference}»")
        return self.get(row["id"])

    def list(self, *, folder: str | None = None, project_id: str | None = None, text: str = "") -> Rows:
        clauses, params = ["1 = 1"], []
        if folder is not None:
            clauses.append("d.folder = ?")
            params.append(folder)
        if project_id:
            clauses.append("d.project_id = ?")
            params.append(project_id)
        if text:
            clauses.append("(instr(lower(d.title), lower(?)) > 0 OR instr(lower(d.filename), lower(?)) > 0)")
            params += [text, text]
        return self._db.all(
            f"SELECT d.*, (SELECT COUNT(*) FROM chunks WHERE document_id = d.id) AS chunks FROM documents d "
            f"WHERE {' AND '.join(clauses)} ORDER BY d.updated_at DESC LIMIT 500",
            params,
        )

    def folders(self) -> Rows:
        return self._db.all("SELECT folder, COUNT(*) AS documents FROM documents GROUP BY folder ORDER BY folder")

    def chunks(self, document_id: str, start: int = 0, limit: int = 20) -> Rows:
        self.get(document_id)
        return self._db.all(
            "SELECT id, seq, text, heading, page FROM chunks WHERE document_id = ? AND seq >= ? ORDER BY seq LIMIT ?",
            (document_id, start, limit),
        )

    def file(self, document_id: str) -> Path:
        path = self._config.documents_dir / self.get(document_id)["path"]
        if not path.is_file():
            raise NotFound("El archivo original ya no está en el disco")
        return path

    def stage(self, document_id: str, directory: Path) -> Path:
        """Copia el original a un espacio de trabajo para que los agentes lo procesen sin tocar el documento guardado."""
        source = self.file(document_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / source.name
        if not target.exists():
            shutil.copyfile(source, target)
        return target

    def update(self, document_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        self.get(document_id)
        allowed = {k: v for k, v in changes.items() if k in ("title", "folder", "project_id")}
        if "folder" in allowed:
            allowed["folder"] = clean_folder(allowed["folder"] or "")
        if "title" in allowed and not (allowed["title"] or "").strip():
            raise Invalid("El título no puede quedar vacío")
        self._set(document_id, **allowed)
        self._bus.emit("document.updated", persist=False, data={"document_id": document_id})
        return self.get(document_id)

    def reindex(self, document_id: str) -> dict[str, Any]:
        self._set(document_id, status="queued", error=None)
        self._enqueue(document_id)
        return self.get(document_id)

    def delete(self, document_id: str, actor: str = "user") -> None:
        document = self.get(document_id)
        with self._db.tx():
            self._drop_chunks(document_id)
            self._db.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        shutil.rmtree(self._config.documents_dir / document_id, ignore_errors=True)
        self._bus.emit(
            "document.deleted",
            f"Documento eliminado: {document['title']}",
            actor=actor,
            project_id=document["project_id"],
            data={"document_id": document_id},
        )

    def _set(self, document_id: str, **changes: Any) -> None:
        self._db.update("documents", document_id, {**changes, "updated_at": now_iso()})
        if "status" in changes:
            self._bus.emit("document.status", persist=False, data={"document_id": document_id, "status": changes["status"]})

    # ── Bandeja de entrada ───────────────────────────────────────────
    def scan_inbox(self) -> Rows:
        """Importa lo que el usuario suelte en data/inbox, cuando el archivo ha dejado de crecer."""
        imported = []
        present: dict[Path, tuple[int, float]] = {}
        for path in sorted(self._config.inbox_dir.rglob("*")):
            if path.is_symlink() or not path.is_file() or path.name.startswith((".", "~$")) or path.suffix == ".error":
                continue
            info = path.stat()
            present[path] = (info.st_size, info.st_mtime)
            if self._inbox_seen.get(path) != present[path] or not info.st_size:
                continue
            folder = str(path.parent.relative_to(self._config.inbox_dir)).removeprefix(".")
            try:
                imported.append(self.add(path.name, path.read_bytes(), folder=folder or "Bandeja", origin="inbox"))
                path.unlink()
            except JarvisError as error:
                path.rename(path.with_name(f"{path.name}.error"))
                self._bus.emit("document.failed", f"Bandeja de entrada: {path.name}: {error.message}", level="error")
            present.pop(path)
        self._inbox_seen = present
        return imported


def cite(hit: dict[str, Any]) -> str:
    """«Contrato.pdf, p. 3 › Pagos»: referencia legible de un fragmento."""
    place = f", p. {hit['page']}" if hit.get("page") else ""
    heading = f" › {one_line(hit['heading'], 80)}" if hit.get("heading") else ""
    return f"{hit['title']}{place}{heading}"
