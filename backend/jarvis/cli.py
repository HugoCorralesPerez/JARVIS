"""Órdenes de mantenimiento: `python -m jarvis.cli doctor|status|backup|restore`. Las usa el comando ./jarvis."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import httpx

from .core.config import Config
from .core.db import Database
from .core.util import local_now
from .llm.download import ModelDownload
from .llm.library import CATALOG
from .tools.sandbox import Sandbox
from .voice.service import STT_MODEL

GREEN, RED, YELLOW, END = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
FOLDERS = ("documents", "workspaces")


def _client(config: Config) -> httpx.Client:
    key = config.data_dir / "session.key"
    token = key.read_text().strip() if key.exists() else ""
    return httpx.Client(base_url=f"http://127.0.0.1:{config.port}", headers={"Authorization": f"Bearer {token}"}, timeout=30)


def _live(config: Config, path: str) -> Any | None:
    try:
        with _client(config) as client:
            response = client.get(path)
            return response.json() if response.status_code == 200 else None
    except httpx.HTTPError:
        return None


# ── Diagnóstico ──────────────────────────────────────────────────────
def _offline(config: Config) -> list[dict[str, Any]]:
    """Sin JARVIS en marcha solo se puede comprobar qué está instalado."""
    models = ModelDownload(config.runtime_dir / "models")
    voice = config.runtime_dir / "hf" / "hub" / f"models--{STT_MODEL.replace('/', '--')}" / "snapshots"
    sandbox = Sandbox(config).status()
    healthy = not config.db_path.exists() or Database(config.db_path).integrity()
    checks = [
        ("Base de datos", healthy, "Íntegra", "Dañada: ./jarvis restore backups/<copia>"),
        ("Motor de modelos", (config.runtime_dir / "ollama" / "ollama").is_file(), "Instalado", "Falta: ./jarvis setup"),
        ("Entorno aislado", sandbox["ok"], "Instalado", "Falta: ./jarvis setup"),
        ("Interfaz", (config.frontend_dist / "index.html").is_file(), "Construida", "Falta: ./jarvis setup"),
        *((m["title"], models.installed(m["name"]), "Descargado", "Falta: ./jarvis setup continúa la descarga") for m in CATALOG),
        ("Transcripción de voz", any(voice.glob("*/weights.*")), "Instalada", "Falta: ./jarvis setup"),
        (
            "ffmpeg",
            bool(shutil.which("ffmpeg", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin")),
            "Instalado",
            "Falta: brew install ffmpeg",
        ),
    ]
    return [{"name": n, "ok": bool(ok), "detail": good if ok else bad} for n, ok, good, bad in checks]


def doctor(config: Config) -> int:
    live = _live(config, "/api/doctor")
    checks = live if live is not None else _offline(config)
    print("Comprobación con JARVIS en marcha" if live is not None else "JARVIS está parado: se comprueba lo instalado")
    for check in checks:
        print(f"  {GREEN}✓{END}" if check["ok"] else f"  {RED}✗{END}", f"{check['name']}: {check['detail']}")
    return 0 if all(c["ok"] for c in checks) else 1


def status(config: Config) -> int:
    resources, overview = _live(config, "/api/resources"), _live(config, "/api/overview")
    if not resources or not overview:
        print(f"{YELLOW}!{END} JARVIS responde pero no acepta la sesión de {config.data_dir}")
        return 1
    models = ", ".join(f"{m['name']} ({m['memory'] / 1e9:.1f} GB)" for m in resources["models"]) or "ninguno"
    print(f"  Modelos en memoria: {models}")
    print(f"  Memoria del Mac: {resources['memory']['percent']:.0f} % · CPU: {resources['cpu']:.0f} %")
    print(f"  Misiones abiertas: {len(overview['runs'])} · Esperan tu decisión: {len(overview['approvals'])}")
    print(f"  Tareas pendientes: {overview['tasks']['open']} · Automatizaciones activas: {overview['automations']['enabled']}")
    return 0


# ── Copias ───────────────────────────────────────────────────────────
def backup(config: Config) -> int:
    """Base de datos (copia consistente aunque esté en uso), documentos y resultados, en un solo archivo."""
    if not config.db_path.exists():
        print("Todavía no hay datos que copiar")
        return 1
    folder = config.root / "backups"
    folder.mkdir(exist_ok=True)
    folder.chmod(0o700)
    target = folder / f"jarvis-completa-{local_now():%Y%m%d-%H%M%S}.tar.gz"
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        snapshot = Database(config.db_path).backup(Path(temporary), "completa")
        partial = Path(temporary) / "copia"
        with tarfile.open(partial, "w:gz") as archive:
            archive.add(snapshot, "jarvis.db")
            for name in FOLDERS:
                if (config.data_dir / name).is_dir():
                    archive.add(config.data_dir / name, name)
        partial.chmod(0o600)
        partial.rename(target)
    print(f"{GREEN}✓{END} Copia creada: {target} ({target.stat().st_size / 1e6:.1f} MB)")
    return 0


def _valid(path: Path) -> bool:
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as database:
            return database.execute("PRAGMA quick_check").fetchone()[0] == "ok" and bool(
                database.execute("SELECT 1 FROM sqlite_master WHERE name = 'conversations'").fetchone()
            )
    except sqlite3.DatabaseError:
        return False


def restore(config: Config, source: Path) -> int:
    """Primero comprueba la copia; después guarda la situación actual; solo entonces la sustituye."""
    if not source.is_file():
        print(f"{RED}✗{END} No existe {source}")
        return 1
    config.data_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.data_dir) as temporary:
        staged = Path(temporary)
        if source.suffix == ".db":
            shutil.copyfile(source, staged / "jarvis.db")
        else:
            with tarfile.open(source) as archive:
                archive.extractall(staged, filter="data")  # rechaza rutas y enlaces que salgan de la carpeta
        if not _valid(staged / "jarvis.db"):
            print(f"{RED}✗{END} Esa copia no es válida: no se ha cambiado nada")
            return 1
        if config.db_path.exists():
            backup(config)
        for leftover in ("jarvis.db-wal", "jarvis.db-shm"):
            (config.data_dir / leftover).unlink(missing_ok=True)
        (staged / "jarvis.db").replace(config.db_path)
        for name in FOLDERS:
            if (staged / name).is_dir():
                shutil.rmtree(config.data_dir / name, ignore_errors=True)
                (staged / name).rename(config.data_dir / name)
    print(f"{GREEN}✓{END} Copia recuperada. Arranca con: ./jarvis start")
    return 0


def main(arguments: list[str]) -> int:
    config = Config.load()
    match arguments:
        case ["doctor"]:
            return doctor(config)
        case ["status"]:
            return status(config)
        case ["backup"]:
            return backup(config)
        case ["restore", source]:
            return restore(config, Path(source).expanduser())
        case ["reveal"]:
            return subprocess.call(["/usr/bin/open", str(config.data_dir)])
    print("Uso: python -m jarvis.cli doctor | status | backup | restore <copia>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
