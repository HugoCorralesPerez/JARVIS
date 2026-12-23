"""Espacios de trabajo: la única zona del disco donde los agentes pueden escribir.

Un programa aislado sí puede crear enlaces simbólicos dentro de su carpeta. Por eso JARVIS, que no está aislado, nunca
los sigue: ni al recorrer carpetas ni al escribir.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from ..core.errors import Denied, NotFound

# Ni siquiera dentro de una carpeta autorizada se leen credenciales.
SENSITIVE = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\.(?!example)[\w-]+)?|\.ssh|\.aws|\.gnupg|\.netrc|\.npmrc|\.pypirc|\.git-credentials|keychains|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)|credentials(?:\.json)?|[^/]+\.(?:pem|key|p12|pfx|keychain(?:-db)?))(?:/|$)"
)

HIDDEN = {".tmp", ".papelera", ".git", "__pycache__", ".pytest_cache", "node_modules", ".venv"}


def write_file(root: Path, path: Path, content: str | bytes) -> None:
    """Escritura atómica dentro de `root`: o queda el archivo nuevo completo o el anterior intacto.

    El temporal se crea en exclusiva con un nombre al azar, y la carpeta se comprueba justo antes: un enlace preparado
    de antemano no puede llevar la escritura a otro sitio del disco.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.parent.resolve().is_relative_to(root.resolve()):
        raise Denied(f"«{path.name}» acabaría fuera del espacio de trabajo", code="path_denied")
    handle, name = tempfile.mkstemp(prefix=".jarvis-", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            os.fchmod(file.fileno(), 0o644)
            file.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def service_folder(root: Path, name: str) -> Path:
    """Carpeta interna (.tmp, .papelera). Si alguien la ha cambiado por un enlace o un archivo, se rehace."""
    folder = root / name
    if folder.is_symlink() or folder.is_file():
        folder.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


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
        """Archivos de verdad, con las mismas exclusiones que al leer uno suelto. Los enlaces simbólicos se omiten."""
        found: list[Path] = []
        base = base or self.root
        outside = not base.is_relative_to(self.root)

        def visible(folder: Path) -> bool:
            if folder.name in HIDDEN or folder.name.startswith("."):
                return False
            return not outside or (folder != self.private and not SENSITIVE.search(f"/{folder.name}/"))

        for current, folders, names in base.walk():
            folders[:] = sorted(f for f in folders if visible(current / f))
            candidates = [current / n for n in sorted(names) if n != ".DS_Store" and not SENSITIVE.search(f"/{n}")]
            found.extend(p for p in candidates if not p.is_symlink())
            if len(found) > 5000:
                break
        return found

    def listing(self, limit: int = 40) -> list[str]:
        return [self.display(p) for p in self.files()[:limit]]
