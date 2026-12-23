"""Contenedor de servicios. Se rellena una vez al arrancar y se pasa a quien lo necesite."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..agents.registry import AgentRegistry
    from ..agents.runner import AgentRunner
    from ..automations.engine import AutomationEngine
    from ..chat.service import ChatService
    from ..knowledge.service import KnowledgeService
    from ..llm.gateway import ModelGateway
    from ..llm.library import ModelLibrary
    from ..llm.ollama import OllamaRuntime
    from ..memory.service import MemoryService
    from ..orchestrator.missions import MissionService
    from ..projects.service import ProjectService
    from ..tools.approvals import ApprovalService
    from ..tools.artifacts import ArtifactStore
    from ..tools.executor import ToolExecutor
    from ..tools.registry import ToolRegistry
    from ..tools.sandbox import Sandbox
    from ..voice.service import VoiceService
    from .awake import Awake
    from .config import Config
    from .db import Database
    from .events import EventBus
    from .notifications import Notifier
    from .observability import Observer
    from .settings import SettingsStore
    from .vectors import VectorIndex


@dataclass
class Services:
    config: Config
    db: Database
    bus: EventBus
    settings: SettingsStore
    notifier: Notifier
    awake: Awake
    vectors: VectorIndex
    models: ModelGateway
    runtime: OllamaRuntime | None
    memory: MemoryService
    knowledge: KnowledgeService
    projects: ProjectService
    artifacts: ArtifactStore
    approvals: ApprovalService
    sandbox: Sandbox
    tools: ToolRegistry
    executor: ToolExecutor
    agents: AgentRegistry
    runner: AgentRunner
    voice: VoiceService
    library: ModelLibrary
    # Estos se necesitan entre sí: `bootstrap.build` los añade cuando el resto ya existe.
    missions: MissionService = field(init=False)
    chat: ChatService = field(init=False)
    automations: AutomationEngine = field(init=False)
    observer: Observer = field(init=False)
    # Trabajos sueltos en segundo plano: se guardan para que no desaparezcan a medias y para cerrarlos al salir.
    background: set[asyncio.Task[Any]] = field(default_factory=set)

    def spawn(self, work: Coroutine[Any, Any, Any], name: str = "") -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(work, name=name or None)
        self.background.add(task)
        task.add_done_callback(self.background.discard)
        return task
