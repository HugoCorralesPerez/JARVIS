"""Contrato común de los proveedores de modelos. El resto del sistema solo conoce estos tipos."""

from __future__ import annotations

import copy
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from ..core.util import new_id

Role = Literal["system", "user", "assistant", "tool"]
OnText = Callable[[str], None]


@dataclass(slots=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str = field(default_factory=lambda: new_id("call"))


@dataclass(slots=True)
class Message:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        return cls(**{**data, "tool_calls": [ToolCall(**c) for c in data.get("tool_calls", [])]})


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(slots=True)
class Request:
    model: str
    messages: list[Message]
    tools: list[ToolSpec] = field(default_factory=list)
    schema: dict[str, Any] | None = None
    temperature: float = 0.4
    num_ctx: int = 16384
    max_tokens: int = 4096
    think: bool = False
    keep_alive_s: int = 600


@dataclass(slots=True)
class Completion:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: str = ""
    provider: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    first_token_ms: int | None = None
    load_ms: int | None = None
    truncated: bool = False  # llegó al máximo de tokens antes de acabar
    cut_call: bool = False  # y lo que se perdió fue una herramienta a medio escribir

    @property
    def unfinished(self) -> bool:
        """Un texto a medias, que se puede continuar. Una herramienta a medias no: hay que repetirla."""
        return self.truncated and bool(self.content.strip()) and not self.cut_call and not self.tool_calls


@dataclass(slots=True)
class ModelInfo:
    name: str
    size: int = 0
    parameters: str = ""
    quantization: str = ""
    capabilities: list[str] = field(default_factory=list)
    loaded: bool = False
    memory: int = 0


@dataclass(slots=True)
class Health:
    ok: bool
    detail: str = ""
    version: str = ""


class Provider(ABC):
    name: str
    local: bool = True

    @abstractmethod
    async def complete(self, request: Request, on_text: OnText | None = None) -> Completion: ...

    @abstractmethod
    async def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def models(self) -> list[ModelInfo]: ...

    @abstractmethod
    async def health(self) -> Health: ...

    async def unload(self, model: str) -> None:
        """Libera la memoria de un modelo, si el proveedor lo permite."""

    async def close(self) -> None:
        """Cierra conexiones."""


def inline_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Aplana `$ref` y quita ruido: los modelos pequeños leen mejor esquemas simples."""
    source = copy.deepcopy(schema)
    definitions = source.pop("$defs", {})

    def walk(node: Any, properties: bool = False) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = walk(definitions[node["$ref"].rsplit("/", 1)[-1]])
            return {**target, **{k: walk(v) for k, v in node.items() if k not in ("$ref", "title", "default")}}
        if not properties and len(node.get("anyOf", [])) == 2 and {"type": "null"} in node["anyOf"]:
            # `X | None` -> X (ya es opcional por no estar en required)
            chosen = next(option for option in node["anyOf"] if option != {"type": "null"})
            rest = {k: v for k, v in node.items() if k != "anyOf"}
            return walk({**chosen, **rest})
        return {
            key: walk(value, properties=key == "properties" and not properties)
            for key, value in node.items()
            if properties or key not in ("title", "default", "additionalProperties")
        }

    return walk(source)


_TAGGED = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.S)
_FENCED = re.compile(r"```(?:json|tool_call)?\s*(\{.*?\})\s*```", re.S)
_XML_CALL = re.compile(r"<function=([\w-]+)>\s*(.*?)\s*</function>", re.S)
_XML_PARAM = re.compile(r"<parameter=([\w-]+)>\s*(.*?)\s*</parameter>", re.S)


def recover_tool_calls(text: str, names: set[str]) -> tuple[str, list[ToolCall]]:
    """Rescata llamadas que un modelo pequeño escribió como texto en vez de usar el canal nativo.

    Solo acepta herramientas ofrecidas en esta petición: un ejemplo de JSON en la respuesta no se ejecuta.
    """
    calls: list[ToolCall] = []

    def accept(raw: str) -> bool:
        try:
            data = json.loads(raw)
        except ValueError:
            return False
        if not isinstance(data, dict):
            return False
        name = data.get("name") or data.get("tool")
        arguments = data.get("arguments", data.get("parameters", {}))
        if name not in names or not isinstance(arguments, dict):
            return False
        calls.append(ToolCall(name=name, arguments=arguments))
        return True

    def xml(match: re.Match[str]) -> str:
        name, body = match.groups()
        if name not in names:
            return match.group()
        arguments: dict[str, Any] = {}
        for key, value in _XML_PARAM.findall(body):
            try:
                arguments[key] = json.loads(value)
            except ValueError:
                arguments[key] = value
        calls.append(ToolCall(name=name, arguments=arguments))
        return ""

    text = _XML_CALL.sub(xml, text)
    for pattern in (_TAGGED, _FENCED):
        text = pattern.sub(lambda m: "" if not m.group(1).strip() or accept(m.group(1)) else m.group(), text)
    stripped = text.strip()
    if not calls and stripped.startswith("{") and stripped.endswith("}") and accept(stripped):
        text = ""
    return text.strip() if calls else text, calls
