"""Ajustes que el usuario cambia desde la app. Cada sección se valida y se guarda como JSON."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .db import Database
from .errors import Invalid, NotFound, explain
from .events import EventBus
from .util import dumps, loads, now_iso

Mode = Literal["auto", "ask", "deny"]
Level = Literal["0", "1", "2", "3", "4"]
Source = Literal["wikipedia", "arxiv", "github", "stackexchange", "hackernews"]
DEFAULT_LEVELS: dict[Level, Mode] = {"0": "auto", "1": "auto", "2": "ask", "3": "ask", "4": "ask"}
ALL_SOURCES: tuple[Source, ...] = ("wikipedia", "arxiv", "github", "stackexchange", "hackernews")
FLOORS: tuple[tuple[Level, str], ...] = (("2", "modificar archivos"), ("4", "acciones externas"))


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class General(Section):
    user_name: str = Field("", max_length=60, description="Cómo se dirige JARVIS a ti")
    reply_style: Literal["conciso", "equilibrado", "detallado"] = "equilibrado"
    notify_desktop: bool = False


class Profile(Section):
    """Cómo se llama a un modelo para un papel concreto."""

    provider: Literal["ollama", "external"] = "ollama"
    model: str = "qwen3.5:4b-q4_K_M"
    num_ctx: int = Field(16384, ge=2048, le=131072)
    temperature: float = Field(0.4, ge=0, le=2)
    max_tokens: int = Field(4096, ge=128, le=16384)
    think: bool = False

    @property
    def reply_room(self) -> int:
        """Lo que se reserva para la respuesta: nunca más de media ventana."""
        return min(self.max_tokens, self.num_ctx // 2)


class PartialProfile(Section):
    provider: Literal["ollama", "external"] | None = None
    model: str | None = None
    num_ctx: int | None = Field(None, ge=2048, le=131072)
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=128, le=16384)
    think: bool | None = None


class Models(Section):
    default: Profile = Profile()
    roles: dict[str, PartialProfile] = Field(
        default_factory=lambda: {
            "planner": PartialProfile(temperature=0.2, max_tokens=3000),
            "auditor": PartialProfile(temperature=0.1, max_tokens=1800),
            "memory": PartialProfile(temperature=0.0, max_tokens=900),
        }
    )
    fallback_model: str = Field("", description="Modelo local que se usa si el principal no está instalado")
    embedding_model: str = "embeddinggemma:300m"
    keep_alive_minutes: int = Field(10, ge=0, le=240)
    request_timeout_s: int = Field(900, ge=20, le=1800)


class Memory(Section):
    enabled: bool = True
    auto_extract: bool = True
    min_importance: int = Field(5, ge=1, le=10)
    confirm_personal: bool = True
    max_injected: int = Field(8, ge=0, le=30)


class Permissions(Section):
    levels: dict[Level, Mode] = Field(default_factory=lambda: dict(DEFAULT_LEVELS))
    tools: dict[str, Mode] = Field(default_factory=dict)
    read_folders: list[str] = Field(default_factory=list, description="Carpetas externas de solo lectura")
    approval_hours: int = Field(24, ge=1, le=168)

    @field_validator("levels")
    @classmethod
    def _floors(cls, value: dict[Level, Mode]) -> dict[Level, Mode]:
        merged: dict[Level, Mode] = {**DEFAULT_LEVELS, **value}
        for level, reason in FLOORS:
            if merged[level] == "auto":
                raise ValueError(f"El nivel {level} ({reason}) siempre exige confirmación humana")
        return merged


class Integrations(Section):
    web: bool = Field(False, description="Permite buscar y leer páginas web (cada acceso pide confirmación)")
    web_sources: list[Source] = Field(default_factory=lambda: list(ALL_SOURCES))
    searxng_url: str = Field("", description="Buscador SearXNG propio, si tienes uno")
    external_models: bool = Field(False, description="Permite usar un proveedor de modelos externo")
    external_daily_tokens: int = Field(100_000, ge=0, description="Límite diario de tokens externos")

    @field_validator("searxng_url")
    @classmethod
    def _http(cls, value: str) -> str:
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("Debe empezar por http:// o https://")
        return value.rstrip("/")


class Voice(Section):
    microphone: bool = Field(False, description="Consentimiento para usar el micrófono al pulsar el botón")
    voice: str = "Mónica"
    rate: int = Field(185, ge=90, le=360)
    language: str = Field("es", pattern=r"^(auto|[a-z]{2})$")
    speak_replies: bool = False


class Autonomy(Section):
    review_plan: bool = Field(True, description="Pedir visto bueno al plan antes de ejecutarlo")
    audit_tasks: bool = True
    max_parallel: int = Field(1, ge=1, le=4)
    max_attempts: int = Field(2, ge=1, le=4)
    max_minutes: int = Field(45, ge=1, le=480)
    max_llm_calls: int = Field(120, ge=4, le=1000)
    max_tool_calls: int = Field(120, ge=4, le=2000)
    max_tokens: int = Field(1_000_000, ge=5_000, le=10_000_000)
    resume_on_start: bool = False
    keep_awake: bool = Field(True, description="Evitar que el Mac se duerma mientras hay un trabajo en marcha, salvo con poca batería")


class Panel(Section):
    id: str
    span: int = Field(4, ge=3, le=12)
    hidden: bool = False


class Dashboard(Section):
    panels: list[Panel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique(self) -> Dashboard:
        ids = [p.id for p in self.panels]
        if len(ids) != len(set(ids)):
            raise ValueError("Hay paneles repetidos")
        return self


SECTIONS: dict[str, type[Section]] = {
    "general": General,
    "models": Models,
    "memory": Memory,
    "permissions": Permissions,
    "integrations": Integrations,
    "voice": Voice,
    "autonomy": Autonomy,
    "dashboard": Dashboard,
}
# Como se llaman en la interfaz: el registro lo lees tú.
TITLES = {
    "general": "General",
    "models": "Modelos",
    "memory": "Memoria",
    "permissions": "Permisos",
    "integrations": "Integraciones",
    "voice": "Voz",
    "autonomy": "Autonomía",
    "dashboard": "Portada",
}


class SettingsStore:
    def __init__(self, db: Database, bus: EventBus):
        self._db = db
        self._bus = bus
        self._cache: dict[str, Section] = {}
        self.reload()

    def reload(self) -> None:
        stored = {r["key"]: loads(r["value"], {}) for r in self._db.all("SELECT key, value FROM settings")}
        for name, model in SECTIONS.items():
            try:
                self._cache[name] = model.model_validate(stored.get(name, {}))
            except ValidationError as error:
                # Un ajuste corrupto no debe impedir arrancar: se vuelve al valor seguro y se avisa.
                self._cache[name] = model()
                self._bus.emit(
                    "settings.reset",
                    f"Los ajustes de {TITLES[name]} no eran válidos y se han restaurado",
                    level="warning",
                    data={"error": str(error)[:500]},
                )

    general: General
    models: Models
    memory: Memory
    permissions: Permissions
    integrations: Integrations
    voice: Voice
    autonomy: Autonomy
    dashboard: Dashboard

    def __getattr__(self, name: str) -> Any:
        try:
            return self.__dict__["_cache"][name]
        except KeyError:
            raise AttributeError(name) from None

    def all(self) -> dict[str, Any]:
        return {name: section.model_dump() for name, section in self._cache.items()}

    def update(self, name: str, changes: dict[str, Any], actor: str = "user") -> Section:
        if name not in SECTIONS:
            raise NotFound(f"No existe la sección de ajustes «{name}»")
        current = self._cache[name].model_dump()
        try:
            section = SECTIONS[name].model_validate({**current, **changes})
        except ValidationError as error:
            problems = explain(error.errors())
            raise Invalid(problems[0]["message"], details=problems) from None
        self._db.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (name, dumps(section.model_dump()), now_iso()),
        )
        self._cache[name] = section
        if name != "dashboard":
            changed = sorted(k for k in changes if current.get(k) != section.model_dump().get(k))
            if changed:
                self._bus.emit(
                    "settings.updated",
                    f"Ajustes cambiados: {TITLES[name]}",
                    actor=actor,
                    data={"section": name, "changed": changed},
                )
        return section
