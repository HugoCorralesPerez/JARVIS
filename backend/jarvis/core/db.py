"""SQLite como única fuente de verdad: relacional, texto completo (FTS5) y vectores (sqlite-vec).

Regla del módulo: nunca hacer `await` dentro de `tx()`. Las consultas son locales y de
microsegundos; las pesadas (búsqueda vectorial) se llaman desde `asyncio.to_thread`.
"""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import sqlite_vec

from .util import utcnow

MIGRATIONS = Path(__file__).parent / "migrations"
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")

Row = dict[str, Any]


def _dict_row(cursor: sqlite3.Cursor, values: tuple[Any, ...]) -> Row:
    return {column[0]: value for column, value in zip(cursor.description, values, strict=True)}


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"Identificador SQL no válido: {name!r}")
    return name


class Database:
    def __init__(self, path: Path, backups_dir: Path | None = None):
        self.path = path
        self.backups_dir = backups_dir
        self._lock = threading.RLock()
        self._depth = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        path.chmod(0o600)
        self._conn.row_factory = _dict_row
        self._conn.enable_load_extension(True)
        sqlite_vec.load(self._conn)
        self._conn.enable_load_extension(False)
        for pragma in (
            "journal_mode=WAL",
            "synchronous=NORMAL",
            "foreign_keys=ON",
            "busy_timeout=5000",
            "secure_delete=ON",  # lo borrado se sobrescribe: olvidar es olvidar
            "temp_store=MEMORY",
        ):
            self._conn.execute(f"PRAGMA {pragma}")

    # ── Migraciones ──────────────────────────────────────────────────
    def migrate(self) -> list[str]:
        """Aplica migraciones pendientes; si ya había datos, hace antes una copia de seguridad."""
        with self._lock:
            self._conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            done = {row["name"] for row in self.all("SELECT name FROM schema_migrations")}
            pending = [p for p in sorted(MIGRATIONS.glob("*.sql")) if p.name not in done]
            if pending and done and self.backups_dir:
                self.backup(self.backups_dir, label="antes-de-migrar")
            for script in pending:
                sql = script.read_text(encoding="utf-8")
                try:
                    self._conn.executescript(
                        f"BEGIN IMMEDIATE;\n{sql}\nINSERT INTO schema_migrations VALUES ('{script.name}', datetime('now'));\nCOMMIT;"
                    )
                except sqlite3.Error:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                    raise
            return [p.name for p in pending]

    # ── Transacciones y consultas ────────────────────────────────────
    @contextmanager
    def tx(self) -> Iterator[Database]:
        """Transacción reentrante: solo la más externa confirma o deshace."""
        with self._lock:
            outer = self._depth == 0
            if outer:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield self
            except BaseException:
                self._depth -= 1
                if outer:
                    self._conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self._conn.execute("COMMIT")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).rowcount

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.tx():
            self._conn.executemany(sql, rows)

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    def one(self, sql: str, params: Iterable[Any] = ()) -> Row | None:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchone()

    def value(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.one(sql, params)
        return next(iter(row.values())) if row else None

    def insert(self, table: str, row: Row) -> int:
        columns = ", ".join(_ident(c) for c in row)
        marks = ", ".join("?" for _ in row)
        with self._lock:
            cursor = self._conn.execute(f"INSERT INTO {_ident(table)} ({columns}) VALUES ({marks})", tuple(row.values()))
            return int(cursor.lastrowid or 0)

    def update(self, table: str, row_id: str | int, changes: Row) -> int:
        if not changes:
            return 0
        assignments = ", ".join(f"{_ident(c)} = ?" for c in changes)
        with self._lock:
            return self._conn.execute(f"UPDATE {_ident(table)} SET {assignments} WHERE id = ?", (*changes.values(), row_id)).rowcount

    # ── Mantenimiento ────────────────────────────────────────────────
    def backup(self, directory: Path, label: str = "manual", keep: int = 14) -> Path:
        """Copia consistente aunque la app esté en uso (API de backup de SQLite)."""
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"jarvis-{utcnow():%Y%m%d-%H%M%S-%f}-{label}.db"
        destination = sqlite3.connect(target)
        try:
            with self._lock:
                self._conn.backup(destination)
        finally:
            destination.close()
        target.chmod(0o600)
        # Se podan por tipo: las copias diarias nunca desplazan a las que hiciste tú.
        for old in sorted(directory.glob(f"jarvis-*-{label}.db"))[:-keep]:
            old.unlink(missing_ok=True)
        return target

    def integrity(self) -> bool:
        return self.value("PRAGMA quick_check") == "ok"

    def close(self) -> None:
        with self._lock:
            self._conn.close()
