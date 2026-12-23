"""Espacios de trabajo: la única zona del disco donde los agentes pueden escribir."""

from __future__ import annotations

import re
from pathlib import Path

from ..core.errors import Denied, NotFound

# Ni siquiera dentro de una carpeta autorizada se leen credenciales.
SENSITIVE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.(?!example)[\w-]+)?|\.ssh|\.aws|\.gnupg|\.netrc|\.npmrc|\.pypirc|\.git-credentials|keychains|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)|credentials(?:\.json)?|[^/]+\.(?:pem|key|p12|pfx|keychain(?:-db)?))(?:/|$)"
)

HIDDEN = {".tmp", ".papelera", ".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}


class Workspace:
    def __init__(self, root: Path, read_folders: list[str] | None = None, private: Path | None = None):
        root.mkdir(parents=True, exist_ok=True)
        self.root = root.resolve()
        self.read_folders = [Path(p).expanduser().resolve() for p in read_folders or []]
        # Datos internos de JARVIS: vetados aunque el usuario autorice una carpeta que los contenga.
        self.private = private.resolve() if private else None

    def resolve(self, raw: str, *, write: bool = False) -> Path:
        """Ruta real (con enlaces simbólicos ya resueltos) o error si se sale de lo permitido."""
        if "\x00" in raw:
            raise Denied("Ruta no válida")
        path = (self.root / Path(raw or ".").expanduser()).resolve()
        if path == self.root or path.is_relative_to(self.root):
            return path
        if not write and any(path == base or path.is_relative_to(base) for base in self.read_folders):
            if (self.private and path.is_relative_to(self.private)) or SENSITIVE.search(str(path)):
                raise Denied(f"«{raw}» contiene datos protegidos y nunca se lee", code="path_protected")
            return path
        hint = (
            "Solo se puede escribir dentro del espacio de trabajo"
            if write
            else ("Está fuera del espacio de trabajo y de las carpetas autorizadas en Ajustes > Permisos")
        )
        raise Denied(f"Acceso denegado a «{raw}». {hint}.", code="path_denied")

    def existing(self, raw: str) -> Path:
        path = self.resolve(raw)
        if not path.exists():
            nearby = ", ".join(self.listing(limit=12)) or "está vacío"
            raise NotFound(f"No existe «{raw}» en el espacio de trabajo. Contenido: {nearby}")
        return path

    def display(self, path: Path) -> str:
        return str(path.relative_to(self.root)) if path.is_relative_to(self.root) else str(path)

    def files(self, base: Path | None = None) -> list[Path]:
        found: list[Path] = []
        for current, folders, names in (base or self.root).walk():
            folders[:] = sorted(f for f in folders if f not in HIDDEN and not f.startswith("."))
            found.extend(current / n for n in sorted(names) if n != ".DS_Store" and not SENSITIVE.search(f"/{n}"))
            if len(found) > 5000:
                break
        return found

    def listing(self, limit: int = 40) -> list[str]:
        return [self.display(p) for p in self.files()[:limit]]
