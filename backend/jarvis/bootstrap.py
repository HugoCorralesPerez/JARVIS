"""Monta JARVIS: crea cada servicio en orden y se los presenta unos a otros. También mantiene el trabajo de fondo."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from .agents.registry import AgentRegistry
from .agents.runner import AgentRunner
from .automations.engine import AutomationEngine
from .chat.service import ChatService
from .core.awake import Awake
from .core.config import Config
from .core.db import Database
from .core.errors import JarvisError
from .core.events import EventBus
from .core.notifications import Notifier
from .core.observability import Observer
from .core.services import Services
from .core.settings import SettingsStore
from .core.util import ago, local_now
from .core.vectors import VectorIndex
from .knowledge.service import KnowledgeService
from .llm.base import Provider
from .llm.external import ExternalProvider
from .llm.gateway import ModelGateway
from .llm.library import ModelLibrary
from .llm.ollama import OllamaProvider, OllamaRuntime
from .memory.service import MemoryService
from .orchestrator.missions import MissionService
from .projects.service import ProjectService
from .tools.approvals import ApprovalService
from .tools.artifacts import ArtifactStore
from .tools.builtin import register_all
from .tools.executor import ToolExecutor
from .tools.policy import Policy
from .tools.registry import ToolRegistry
from .tools.sandbox import Sandbox
from .voice.service import VoiceService

log = logging.getLogger("jarvis")

KEEP_EVENTS_DAYS = 120
KEEP_METRICS_DAYS = 180


def build(config: Config, providers: dict[str, Provider] | None = None) -> Services:
    """Todos los servicios, listos para usar. Las pruebas pasan sus propios proveedores de modelos."""
    config.ensure_dirs()
    db = Database(config.db_path, config.backups_dir)
    db.migrate()
    bus = EventBus(db)
    settings = SettingsStore(db, bus)
    runtime = None
    if providers is None:
        runtime = OllamaRuntime(config)
        providers = {
            "ollama": OllamaProvider(config.ollama_url, runtime),
            "external": ExternalProvider(config.external_base_url, config.external_api_key),
        }
    models = ModelGateway(db, bus, settings, providers)
    vectors = VectorIndex(db)
    notifier = Notifier(db, bus, settings)
    awake = Awake(settings, enabled=config.background_jobs)
    approvals = ApprovalService(db, bus, settings, notifier)
    tools = ToolRegistry()
    register_all(tools)
    executor = ToolExecutor(db, bus, tools, Policy(db, settings), approvals)
    agents = AgentRegistry(db, bus, tools)
    # Misiones, chat y automatizaciones se necesitan entre sí: reciben el contenedor y se añaden a él a continuación.
    services = Services(
        config=config,
        db=db,
        bus=bus,
        settings=settings,
        notifier=notifier,
        awake=awake,
        vectors=vectors,
        models=models,
        runtime=runtime,
        memory=MemoryService(db, bus, settings, models, vectors),
        knowledge=KnowledgeService(config, db, bus, models, vectors, awake),
        projects=ProjectService(config, db, bus, models),
        artifacts=ArtifactStore(config, db, bus),
        approvals=approvals,
        sandbox=Sandbox(config),
        tools=tools,
        executor=executor,
        agents=agents,
        runner=AgentRunner(db, bus, settings, models, agents, tools, executor),
        voice=VoiceService(config, db, bus, settings),
        library=ModelLibrary(config, bus, notifier, awake),
    )
    services.missions = MissionService(services)
    services.chat = ChatService(services)
    services.automations = AutomationEngine(services)
    services.observer = Observer(services)
    return services


class Lifecycle:
    """Encendido y apagado ordenados, y las tareas periódicas: horarios, bandeja de entrada, caducidades y limpieza."""

    def __init__(self, services: Services):
        self._s = services
        self._jobs: list[asyncio.Task[None]] = []
        self._tidied = ""

    async def start(self) -> None:
        s = self._s
        s.bus.attach_loop(asyncio.get_running_loop())
        # Lo que estaba ejecutándose cuando se cerró no terminó: queda dicho así, y no se repite a ciegas.
        s.db.execute("UPDATE tool_calls SET status = 'interrupted', error = 'JARVIS se cerró durante la acción' WHERE status = 'running'")
        s.chat.recover()
        s.missions.recover()
        s.automations.recover()
        if not s.config.background_jobs:
            return
        self._jobs = [asyncio.create_task(s.knowledge.worker(), name="indexador")]
        for name, seconds, work in (
            ("horarios", 5, self._clock),
            ("bandeja", 4, self._inbox),
            ("vectores", 90, self._vectors),
            ("limpieza", 600, self._tidy),
        ):
            self._jobs.append(asyncio.create_task(self._every(name, seconds, work), name=name))
        if s.runtime:
            s.spawn(self._warm(), "motor de modelos")

    async def stop(self) -> None:
        s = self._s
        for job in self._jobs:
            job.cancel()
        # Primero lo que lanza trabajo, después el trabajo, y al final aquello de lo que depende.
        await s.automations.stop()
        await s.missions.stop()
        await s.chat.shutdown()
        pending = [*self._jobs, *s.background]
        for job in pending:
            job.cancel()
        if pending:
            await asyncio.wait(pending, timeout=10)
        await s.library.stop()
        await s.voice.close()
        for provider in s.models.providers.values():
            await provider.close()
        if s.runtime:
            await s.runtime.stop()
        s.awake.close()
        s.db.close()

    @staticmethod
    async def _every(name: str, seconds: float, work: Callable[[], Awaitable[Any]]) -> None:
        while True:
            try:
                await work()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Fallo en la tarea periódica «%s»", name)
            await asyncio.sleep(seconds)

    async def _clock(self) -> None:
        self._s.automations.tick()
        self._s.approvals.expire()

    async def _inbox(self) -> None:
        self._s.knowledge.scan_inbox()

    async def _vectors(self) -> None:
        """Completa lo que se guardó mientras el modelo de búsqueda no estaba disponible."""
        s = self._s
        if s.models.gate.queued:
            return
        with suppress(JarvisError):
            await s.knowledge.finish_partial()
            await s.memory.embed_missing()

    async def _warm(self) -> None:
        with suppress(JarvisError):
            assert self._s.runtime
            await self._s.runtime.ensure()

    async def _tidy(self) -> None:
        """Una vez al día: copia de seguridad, revisión de la memoria y poda de registros antiguos."""
        day = local_now().date().isoformat()
        if self._tidied == day:
            return
        self._tidied = day
        s = self._s
        started = time.perf_counter()
        if not any(day.replace("-", "") in p.name for p in s.config.backups_dir.glob("jarvis-*-diaria.db")):
            await asyncio.to_thread(s.db.backup, s.config.backups_dir, "diaria")
        s.memory.maintain()
        s.db.execute("DELETE FROM events WHERE ts < ?", (ago(days=KEEP_EVENTS_DAYS),))
        s.db.execute("DELETE FROM model_calls WHERE ts < ?", (ago(days=KEEP_METRICS_DAYS),))
        s.db.execute("DELETE FROM notifications WHERE read = 1 AND created_at < ?", (ago(days=30),))
        log.info("Mantenimiento diario hecho en %.1f s", time.perf_counter() - started)
