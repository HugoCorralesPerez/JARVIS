"""Modelos recomendados y gestor de descargas para la interfaz."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

import psutil

from ..core.awake import Awake
from ..core.config import Config
from ..core.errors import Conflict, Invalid, JarvisError
from ..core.events import EventBus
from ..core.notifications import Notifier
from .download import ModelDownload, Speed

log = logging.getLogger("jarvis.models")

GB = 1_000_000_000
# `memory`: lo que ocupa cargado con 16k de contexto, aproximadamente. Sirve para no recomendar lo que no cabe.
CATALOG: list[dict[str, Any]] = [
    {
        "name": "qwen3.5:4b-q4_K_M",
        "title": "Qwen 3.5 4B",
        "size": 3.32 * GB,
        "memory": 4.6 * GB,
        "use": "chat",
        "note": "Rápido y ligero. Deja sitio para el resto de tus aplicaciones.",
    },
    {
        "name": "qwen3.5:9b-q4_K_M",
        "title": "Qwen 3.5 9B",
        "size": 6.55 * GB,
        "memory": 8.4 * GB,
        "use": "chat",
        "note": "El más capaz que cabe con holgura en 16 GB. Mejor en planificación, código y auditoría.",
    },
    {
        "name": "embeddinggemma:300m",
        "title": "EmbeddingGemma 300M",
        "size": 0.62 * GB,
        "memory": 0.7 * GB,
        "use": "embedding",
        "note": "Búsqueda por significado en documentos y memoria.",
    },
]
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)?(?::[A-Za-z0-9._-]+)?$")


class ModelLibrary:
    def __init__(self, config: Config, bus: EventBus, notifier: Notifier, awake: Awake):
        self._bus = bus
        self._awake = awake
        self._notifier = notifier
        self._folder = config.runtime_dir / "models"
        self._download = ModelDownload(self._folder)
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self.progress: dict[str, dict[str, Any]] = {}

    def catalog(self, installed: set[str]) -> list[dict[str, Any]]:
        total = psutil.virtual_memory().total
        return [
            {
                **m,
                "installed": m["name"] in installed,
                "fits": m["memory"] < total * 0.62,
                "partial": None if m["name"] in installed or m["name"] in self._jobs else self._download.partial(m["name"]),
            }
            for m in CATALOG
        ]

    def start(self, name: str) -> dict[str, Any]:
        if not NAME.match(name):
            raise Invalid("Ese nombre de modelo no es válido")
        if name in self._jobs:
            raise Conflict("Ya se está descargando")
        known = next((m for m in CATALOG if m["name"] == name), None)
        if known and psutil.disk_usage(str(self._folder.parent)).free < known["size"] + 5 * GB:
            raise Conflict("No queda espacio suficiente en el disco")
        self.progress[name] = {"model": name, "done": 0, "total": int(known["size"]) if known else 0, "speed": 0, "status": "downloading"}
        self._jobs[name] = asyncio.get_running_loop().create_task(self._pull(name), name=f"descarga:{name}")
        self._bus.emit("model.download_started", f"Descargando el modelo {name}", actor="user")
        return self.progress[name]

    def cancel(self, name: str) -> None:
        job = self._jobs.get(name)
        if job is None:
            raise Conflict("Ese modelo no se está descargando")
        job.cancel()

    async def _pull(self, name: str) -> None:
        last, meter = 0.0, Speed()

        def report(model: str, done: int, total: int) -> None:
            nonlocal last
            self.progress[name].update(done=done, total=total, speed=round(meter.update(done)))
            if time.monotonic() - last > 1 or done == total:
                last = time.monotonic()
                self._bus.emit("model.progress", persist=False, data=dict(self.progress[name]))

        try:
            with self._awake.during(f"descarga:{name}"):
                await self._download.pull(name, report)
            self.progress.pop(name)
            self._bus.emit("model.downloaded", f"Modelo listo: {name}", data={"model": name})
            self._notifier.send("Modelo listo", name, level="success", link="/settings?section=models")
        except asyncio.CancelledError:
            self.progress.pop(name, None)
            self._bus.emit("model.progress", persist=False, data={"model": name, "status": "cancelled"})
            raise
        except JarvisError as error:
            self.progress[name].update(status="error", error=error.message)
            self._bus.emit("model.download_failed", f"No se pudo descargar {name}: {error.message}", level="error", data={"model": name})
        finally:
            self._jobs.pop(name, None)

    async def stop(self) -> None:
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.wait(jobs, timeout=5)
