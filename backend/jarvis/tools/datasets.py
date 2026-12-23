"""Acceso de solo lectura a datos tabulares: CSV, Excel, JSON y Parquet con DuckDB; SQLite con su propio motor."""

from __future__ import annotations

import csv
import re
import sqlite3
import tempfile
import threading
from contextlib import suppress
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote

import duckdb

from ..core.errors import Invalid
from ..core.util import slugify

SQLITE = {".db", ".sqlite", ".sqlite3"}
FORMATS = {".csv", ".tsv", ".xlsx", ".json", ".jsonl", ".ndjson", ".parquet", *SQLITE}
MAX_BYTES = 500 * 1024**2


def plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    return value


def table_text(columns: list[str], rows: list[tuple[Any, ...]], limit: int = 40) -> str:
    def cell(value: Any) -> str:
        value = plain(value)
        text = "" if value is None else f"{value:.6g}" if isinstance(value, float) else str(value)
        return re.sub(r"\s+", " ", text).replace("|", "/")[:120]

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows[:limit]]
    if len(rows) > limit:
        lines.append(f"(… {len(rows) - limit} filas más)")
    return "\n".join(lines)


class Dataset:
    """Los datos se copian a memoria y después se cierra todo acceso externo: la consulta no puede tocar el disco."""

    def __init__(self, path: Path, timeout_s: float = 20):
        if path.suffix.lower() not in FORMATS:
            raise Invalid(f"No sé analizar «{path.suffix}». Formatos: {', '.join(sorted(FORMATS))}")
        if path.stat().st_size > MAX_BYTES:
            raise Invalid("El archivo de datos supera 500 MB")
        self.path = path
        self.timeout_s = timeout_s
        self.is_sqlite = path.suffix.lower() in SQLITE
        self._lite: sqlite3.Connection | None = None
        self._duck: duckdb.DuckDBPyConnection | None = None
        try:
            if self.is_sqlite:
                self._open_sqlite()
            else:
                self._open_duck()
        except (duckdb.Error, sqlite3.Error, ValueError, KeyError, OSError) as error:
            self.close()
            raise Invalid(f"No se pudo abrir «{path.name}»: {str(error).splitlines()[0][:240]}") from None

    def __enter__(self) -> Dataset:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        for connection in (self._lite, self._duck):
            if connection:
                connection.close()

    # ── Carga ────────────────────────────────────────────────────────
    def _open_sqlite(self) -> None:
        self._lite = sqlite3.connect(f"file:{quote(str(self.path))}?mode=ro", uri=True, check_same_thread=False)
        self._lite.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}

        def authorize(action: int, first: str | None, second: str | None, *_: Any) -> int:
            if action in allowed or (action == sqlite3.SQLITE_FUNCTION and second != "load_extension"):
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_PRAGMA and first in ("table_info", "foreign_key_list", "index_list"):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        self._lite.set_authorizer(authorize)

    def _open_duck(self) -> None:
        con = self._duck = duckdb.connect(":memory:", config={"memory_limit": "1GB", "threads": 4})
        con.execute("SET autoinstall_known_extensions = false")
        suffix = self.path.suffix.lower()
        with tempfile.TemporaryDirectory(prefix="jarvis-datos-") as folder:
            # DuckDB trata *, ? y [ ] como comodines y podría abrir otros archivos: siempre recibe un nombre neutro.
            source = Path(folder) / f"datos{suffix}"
            source.symlink_to(self.path)
            if suffix in (".csv", ".tsv"):
                self._load_csv(con, "datos", source)
            elif suffix == ".parquet":
                con.execute("CREATE TABLE datos AS SELECT * FROM read_parquet(?)", [str(source)])
            elif suffix in (".json", ".jsonl", ".ndjson"):
                con.execute("CREATE TABLE datos AS SELECT * FROM read_json_auto(?)", [str(source)])
            else:
                self._load_excel(con)
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")

    @staticmethod
    def _load_csv(con: duckdb.DuckDBPyConnection, table: str, path: Path) -> None:
        """Detecta también el formato español: separador «;» y coma decimal."""
        sample = path.read_bytes()[:65536].decode("utf-8", errors="replace")
        options = ""
        if sample.count(";") > sample.count(",") / 2 and re.search(r"(?:^|;)-?\d+(?:\.\d{3})*,\d+(?:;|\r?$)", sample, re.M):
            options = ", delim = ';', decimal_separator = ','"
        encodings = ("utf-8", "latin-1") if "�" in sample else ("utf-8",)
        for position, encoding in enumerate(encodings):
            try:
                con.execute(
                    f"CREATE TABLE \"{table}\" AS SELECT * FROM read_csv(?, sample_size = 50000, encoding = '{encoding}'{options})",
                    [str(path)],
                )
                return
            except duckdb.Error:
                if position == len(encodings) - 1:
                    raise

    def _load_excel(self, con: duckdb.DuckDBPyConnection) -> None:
        from openpyxl import load_workbook

        book = load_workbook(self.path, read_only=True, data_only=True)
        names: set[str] = set()
        for sheet in book.worksheets:
            rows = [r for r in sheet.iter_rows(values_only=True) if any(v is not None for v in r)]
            if len(rows) < 2:
                continue
            name = "datos" if not names else slugify(sheet.title, "hoja", 40).replace("-", "_")
            while name in names:
                name += "_2"
            names.add(name)
            header = [str(v).strip() if v is not None else f"columna_{i + 1}" for i, v in enumerate(rows[0])]
            with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="", encoding="utf-8", delete=False) as handle:
                writer = csv.writer(handle)
                writer.writerow(header)
                writer.writerows(["" if v is None else plain(v) for v in row] for row in rows[1:])
            try:
                self._load_csv(con, name, Path(handle.name))
            finally:
                Path(handle.name).unlink(missing_ok=True)
        if not names:
            raise ValueError("el libro no tiene ninguna hoja con datos")

    # ── Consulta ─────────────────────────────────────────────────────
    def query(self, sql: str, limit: int = 2000) -> tuple[list[str], list[tuple[Any, ...]]]:
        sql = sql.strip().rstrip(";")
        if not re.match(r"(?is)^\s*(?:select|with|describe|summarize|from)\b", sql):
            raise Invalid("Solo se admiten consultas de lectura (SELECT o WITH)")
        connection: Any = self._lite or self._duck
        if self._duck and len(duckdb.extract_statements(sql)) != 1:
            raise Invalid("Escribe una sola consulta")
        timer = threading.Timer(self.timeout_s, connection.interrupt)
        timer.start()
        try:
            cursor = connection.execute(sql)
            rows = cursor.fetchmany(limit)
            return [d[0] for d in cursor.description], [tuple(plain(v) for v in row) for row in rows]
        except (duckdb.InterruptException, sqlite3.OperationalError) as error:
            if "interrupt" in str(error).lower():
                raise Invalid(f"La consulta tardó más de {self.timeout_s:.0f} s: acótala") from None
            raise Invalid(f"Error en la consulta: {str(error).splitlines()[0][:300]}. {self._hint()}") from None
        except (duckdb.Error, sqlite3.Error, sqlite3.Warning) as error:
            raise Invalid(f"Error en la consulta: {str(error).splitlines()[0][:300]}. {self._hint()}") from None
        finally:
            timer.cancel()

    def _hint(self) -> str:
        parts = [f"{t}({', '.join(c for c, _ in columns)})" for t, columns, _ in self.tables()]
        return f"Tablas: {'; '.join(parts)[:700]}"

    def tables(self) -> list[tuple[str, list[tuple[str, str]], int]]:
        result = []
        if self._lite:
            names = [
                r[0]
                for r in self._lite.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            for name in names[:60]:
                safe = name.replace('"', '""')
                columns = [(r[1], r[2] or "?") for r in self._lite.execute(f'PRAGMA table_info("{safe}")')]
                result.append((name, columns, self._lite.execute(f'SELECT COUNT(*) FROM "{safe}"').fetchone()[0]))
        elif self._duck:
            for (name,) in self._duck.execute("SELECT table_name FROM duckdb_tables() ORDER BY table_oid").fetchall():
                columns = [(r[0], r[1]) for r in self._duck.execute(f'DESCRIBE "{name}"').fetchall()]
                count = self._duck.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()
                result.append((name, columns, count[0] if count else 0))
        return result

    def profile(self) -> str:
        """Radiografía de los datos: columnas, tipos, huecos, rangos y una muestra."""
        parts = []
        for name, columns, count in self.tables():
            parts.append(f"## Tabla `{name}`: {count} filas, {len(columns)} columnas")
            quoted = '"' + name.replace('"', '""') + '"'
            if self._duck:
                summary = self._duck.execute(f"SUMMARIZE {quoted}").fetchall()
                rows = []
                for column in summary:
                    label, kind, low, high, distinct, mean, std, *_, nulls = column
                    rows.append((label, kind, low, high, distinct, *(self._decimal(v) for v in (mean, std)), f"{float(nulls or 0):.1f} %"))
                header = ["columna", "tipo", "mínimo", "máximo", "distintos (aprox.)", "media", "desviación", "vacíos"]
                parts.append(table_text(header, rows, 60))
            else:
                parts.append(", ".join(f"{c} ({t})" for c, t in columns))
            if len(parts) > 16:
                break
            sample_columns, sample = self.query(f"SELECT * FROM {quoted} LIMIT 5")
            parts.append("Muestra:\n" + table_text(sample_columns, sample))
        return "\n\n".join(parts)

    @staticmethod
    def _decimal(value: Any) -> Any:
        with suppress(TypeError, ValueError):
            return round(float(value), 4)
        return value
