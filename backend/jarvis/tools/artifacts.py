"""Registro de los archivos que producen los agentes: quién, cuándo y con qué contenido exacto."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.config import Config
from ..core.db import Database
from ..core.errors import Denied, NotFound
from ..core.events import EventBus
from ..core.util import new_id, now_iso

if TYPE_CHECKING:
    from ..projects.service import ProjectService

KINDS = {
    "documento": {".md", ".docx", ".html", ".txt", ".pdf", ".rtf"},
    "código": {".py", ".js", ".ts", ".tsx", ".jsx", ".css", ".sh", ".sql", ".rs", ".go", ".java", ".c", ".cpp", ".swift"},
    "datos": {".csv", ".xlsx", ".json", ".parquet", ".db", ".sqlite", ".tsv"},
    "gráfico": {".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif"},
}


Rows = list[dict[str, Any]]


def kind_of(path: Path) -> str:
    return next((kind for kind, suffixes in KINDS.items() if path.suffix.lower() in suffixes), "archivo")


class ArtifactStore:
    def __init__(self, config: Config, db: Database, bus: EventBus):
        self._base = config.workspaces_dir
        self._db = db
        self._bus = bus

    def register(
        self,
        path: Path,
        *,
        agent_id: str,
        title: str = "",
        run_id: str | None = None,
        task_id: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        path = path.resolve()
        relative = str(path.relative_to(self._base.resolve()))
        content = path.read_bytes()
        row = {
            "run_id": run_id,
            "task_id": task_id,
            "project_id": project_id,
            "agent_id": agent_id,
            "title": title or path.name,
            "kind": kind_of(path),
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "updated_at": now_iso(),
        }
        existing = self._db.one("SELECT id, sha256 FROM artifacts WHERE path = ?", (relative,))
        if existing:
            if existing["sha256"] == row["sha256"]:
                return self.get(existing["id"])
            self._db.update("artifacts", existing["id"], row)
            artifact_id = existing["id"]
        else:
            artifact_id = new_id("art")
            self._db.insert("artifacts", {"id": artifact_id, "path": relative, "created_at": row["updated_at"], **row})
        self._bus.emit(
            "artifact.saved",
            f"{'Actualizado' if existing else 'Creado'}: {row['title']}",
            actor=agent_id,
            run_id=run_id,
            project_id=project_id,
            data={"artifact_id": artifact_id, "path": relative},
        )
        return self.get(artifact_id)

    def sweep(self, root: Path, files: list[Path], since: float, **owner: Any) -> list[dict[str, Any]]:
        """Registra lo que haya creado o cambiado un proceso aislado desde `since`."""
        found = []
        for path in files:
            if path.is_symlink() or not path.is_file():
                continue
            info = path.stat()
            if info.st_mtime >= since and info.st_size <= 50_000_000 and path.resolve().is_relative_to(root):
                found.append(self.register(path, **owner))
        return found

    def write_report(self, projects: ProjectService, project_id: str, agent_id: str, **owner: Any) -> tuple[dict[str, Any], str]:
        """Guarda el informe del proyecto en su carpeta. Devuelve el archivo registrado y su texto."""
        project, text = projects.get(project_id), projects.report(project_id)
        path = projects.workspace(project_id) / "informes" / f"informe-{projects.report_stamp()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        artifact = self.register(path, agent_id=agent_id, title=f"Informe de {project['name']}", project_id=project_id, **owner)
        return artifact, text

    def get(self, artifact_id: str) -> dict[str, Any]:
        row = self._db.one("SELECT * FROM artifacts WHERE id = ?", (artifact_id,))
        if not row:
            raise NotFound("Ese archivo no existe")
        return row

    def list(self, *, run_id: str | None = None, project_id: str | None = None, limit: int = 200) -> Rows:
        clauses, params = [], []
        for column, value in (("run_id", run_id), ("project_id", project_id)):
            if value:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._db.all(f"SELECT * FROM artifacts {where} ORDER BY updated_at DESC LIMIT ?", (*params, limit))

    def created_by_run(self, path: Path, run_id: str | None) -> bool:
        if not run_id:
            return False
        try:
            relative = str(path.resolve().relative_to(self._base.resolve()))
        except ValueError:
            return False
        return self._db.one("SELECT 1 AS yes FROM artifacts WHERE path = ? AND run_id = ?", (relative, run_id)) is not None

    def file(self, artifact_id: str) -> Path:
        path = (self._base / self.get(artifact_id)["path"]).resolve()
        if not path.is_relative_to(self._base.resolve()):
            raise Denied("Ruta fuera del espacio de trabajo")
        if not path.is_file():
            raise NotFound("El archivo ya no está en el disco")
        return path
