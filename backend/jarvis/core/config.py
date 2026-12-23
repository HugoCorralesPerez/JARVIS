"""Configuración de arranque (rutas, puertos). Lo que el usuario cambia en la app vive en settings.py."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


@dataclass(frozen=True)
class Config:
    root: Path
    data_dir: Path
    runtime_dir: Path
    host: str = "127.0.0.1"
    port: int = 8420
    ollama_url: str = "http://127.0.0.1:11535"
    manage_ollama: bool = True
    external_base_url: str = ""
    external_api_key: str = ""
    background_jobs: bool = True

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jarvis.db"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def documents_dir(self) -> Path:
        return self.data_dir / "documents"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def voice_dir(self) -> Path:
        return self.data_dir / "voice"

    @property
    def sandbox_env(self) -> Path:
        return self.runtime_dir / "envs" / "sandbox"

    @property
    def voice_env(self) -> Path:
        return self.runtime_dir / "envs" / "voice"

    @property
    def frontend_dist(self) -> Path:
        return self.root / "frontend" / "dist"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.workspaces_dir,
            self.documents_dir,
            self.inbox_dir,
            self.logs_dir,
            self.backups_dir,
            self.voice_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
        # Contiene conversaciones y memoria personal: solo el usuario puede entrar.
        self.data_dir.chmod(0o700)

    @classmethod
    def load(cls, env: dict[str, str] | None = None) -> Config:
        values = {**_read_env_file(ROOT / ".env"), **(os.environ if env is None else env)}

        def path(key: str, default: Path) -> Path:
            raw = values.get(key)
            if not raw:
                return default
            candidate = Path(raw).expanduser()
            return candidate if candidate.is_absolute() else (ROOT / candidate).resolve()

        return cls(
            root=ROOT,
            data_dir=path("JARVIS_DATA_DIR", ROOT / "data"),
            runtime_dir=path("JARVIS_RUNTIME_DIR", ROOT / ".runtime"),
            port=int(values.get("JARVIS_PORT", "8420")),
            ollama_url=values.get("JARVIS_OLLAMA_URL", "http://127.0.0.1:11535").rstrip("/"),
            manage_ollama=values.get("JARVIS_MANAGE_OLLAMA", "1") not in ("0", "false", "no"),
            external_base_url=values.get("JARVIS_EXTERNAL_BASE_URL", "").rstrip("/"),
            external_api_key=values.get("JARVIS_EXTERNAL_API_KEY", ""),
            background_jobs=values.get("JARVIS_BACKGROUND_JOBS", "1") not in ("0", "false", "no"),
        )
