"""Índices vectoriales sobre sqlite-vec. Si cambia el modelo de embeddings, el índice se reconstruye."""

from __future__ import annotations

from collections.abc import Sequence

import sqlite_vec

from .db import Database
from .util import dumps, loads, now_iso

TABLES = ("memories", "chunks")


class VectorIndex:
    def __init__(self, db: Database):
        self._db = db

    def _meta(self) -> dict:
        return loads(self._db.value("SELECT value FROM settings WHERE key = '_vectors'"), {})

    @property
    def model(self) -> str | None:
        return self._meta().get("model")

    def ready(self, model: str) -> bool:
        return self._meta().get("model") == model

    def prepare(self, model: str, dimensions: int) -> bool:
        """Crea las tablas para este modelo. Devuelve True si hay que volver a calcular lo indexado."""
        meta = self._meta()
        if meta.get("model") == model and meta.get("dimensions") == dimensions:
            return False
        with self._db.tx():
            for table in TABLES:
                self._db.execute(f"DROP TABLE IF EXISTS vec_{table}")
                self._db.execute(
                    f"CREATE VIRTUAL TABLE vec_{table} USING vec0("
                    f"id INTEGER PRIMARY KEY, embedding float[{int(dimensions)}] distance_metric=cosine)"
                )
            self._db.execute("UPDATE chunks SET embedded = 0")
            self._db.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES ('_vectors', ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (dumps({"model": model, "dimensions": dimensions}), now_iso()),
            )
        return bool(meta)

    def put(self, table: str, items: Sequence[tuple[int, Sequence[float]]]) -> None:
        assert table in TABLES
        with self._db.tx():
            for item_id, vector in items:
                self._db.execute(f"DELETE FROM vec_{table} WHERE id = ?", (item_id,))
                self._db.execute(
                    f"INSERT INTO vec_{table} (id, embedding) VALUES (?, ?)",
                    (item_id, sqlite_vec.serialize_float32(list(vector))),
                )

    def ids(self, table: str) -> set[int]:
        assert table in TABLES
        return {row["id"] for row in self._db.all(f"SELECT id FROM vec_{table}")} if self._meta() else set()

    def remove(self, table: str, ids: Sequence[int]) -> None:
        assert table in TABLES
        if self._meta():
            with self._db.tx():
                for item_id in ids:
                    self._db.execute(f"DELETE FROM vec_{table} WHERE id = ?", (item_id,))

    def search(self, table: str, vector: Sequence[float], limit: int, within: Sequence[int] | None = None) -> list[tuple[int, float]]:
        """Vecinos más próximos como (id, similitud = 1 - distancia coseno), opcionalmente dentro de un subconjunto."""
        assert table in TABLES
        if not self._meta() or (within is not None and not within):
            return []
        scope, extra = ("", ()) if within is None else (" AND id IN (SELECT value FROM json_each(?))", (dumps(list(within)),))
        rows = self._db.all(
            f"SELECT id, distance FROM vec_{table} WHERE embedding MATCH ? AND k = ?{scope} ORDER BY distance",
            (sqlite_vec.serialize_float32(list(vector)), min(limit, 4096), *extra),
        )
        return [(row["id"], 1.0 - row["distance"]) for row in rows]
