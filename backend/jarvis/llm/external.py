"""Proveedor externo compatible con la API de OpenAI (también sirve LM Studio, llama.cpp, vLLM…).

Está apagado de fábrica. Para usarlo hacen falta dos decisiones explícitas del usuario: definir la clave
en `.env` y activar «Modelos externos» en Ajustes. Solo entonces los datos salen del Mac.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from ..core.errors import ModelError, Unavailable
from .base import Completion, Health, Message, ModelInfo, OnText, Provider, Request, ToolCall


def _wire(message: Message) -> dict[str, Any]:
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    body: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        body["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments, ensure_ascii=False)}}
            for c in message.tool_calls
        ]
    return body


class ExternalProvider(Provider):
    name = "external"
    local = False

    def __init__(self, base_url: str, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self.configured = bool(base_url)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            base_url=base_url or "http://localhost:9",
            headers=headers,
            timeout=httpx.Timeout(120, connect=10),
            transport=transport,
        )

    def _check(self) -> None:
        if not self.configured:
            raise Unavailable("No hay ningún proveedor externo configurado en .env", code="external_unconfigured")

    async def complete(self, request: Request, on_text: OnText | None = None) -> Completion:
        self._check()
        messages = [_wire(m) for m in request.messages]
        if request.messages and request.messages[-1].role == "assistant":  # aquí no se puede seguir un texto empezado sin pedirlo
            messages.append({"role": "user", "content": "Se ha cortado por larga. Sigue exactamente donde lo dejaste, sin repetir nada."})
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if request.tools:
            payload["tools"] = [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in request.tools
            ]
        if request.schema:
            payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "respuesta", "schema": request.schema}}
        result = Completion(model=request.model, provider=self.name)
        started = time.perf_counter()
        parts: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as response:
                if response.status_code != 200:
                    body = (await response.aread()).decode(errors="replace")
                    raise ModelError(f"El proveedor externo respondió {response.status_code}: {body[:200]}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    chunk = json.loads(raw)
                    if usage := chunk.get("usage"):
                        result.prompt_tokens = usage.get("prompt_tokens", 0)
                        result.completion_tokens = usage.get("completion_tokens", 0)
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta") or {}
                        if result.first_token_ms is None and (delta.get("content") or delta.get("tool_calls")):
                            result.first_token_ms = int((time.perf_counter() - started) * 1000)
                        if text := delta.get("content"):
                            parts.append(text)
                            if on_text:
                                on_text(text)
                        for piece in delta.get("tool_calls") or []:
                            slot = calls.setdefault(piece.get("index", 0), {"id": "", "name": "", "arguments": ""})
                            slot["id"] = piece.get("id") or slot["id"]
                            function = piece.get("function") or {}
                            slot["name"] += function.get("name") or ""
                            slot["arguments"] += function.get("arguments") or ""
                        result.truncated = choice.get("finish_reason") == "length" or result.truncated
            for slot in calls.values():
                try:
                    arguments = json.loads(slot["arguments"] or "{}")
                except json.JSONDecodeError:
                    if not result.truncated:
                        raise
                    result.cut_call = True
                    continue
                call = ToolCall(name=slot["name"], arguments=arguments)
                if slot["id"]:
                    call.id = slot["id"]
                result.tool_calls.append(call)
        except httpx.TransportError as error:
            raise Unavailable(f"Sin conexión con el proveedor externo ({type(error).__name__})", code="model_connection") from error
        except json.JSONDecodeError as error:
            raise ModelError("El proveedor externo devolvió una respuesta ilegible") from error
        result.content = "".join(parts)
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        self._check()
        response = await self._client.post("/embeddings", json={"model": model, "input": texts})
        if response.status_code != 200:
            raise ModelError(f"El proveedor externo respondió {response.status_code}")
        return [item["embedding"] for item in sorted(response.json()["data"], key=lambda d: d["index"])]

    async def models(self) -> list[ModelInfo]:
        if not self.configured:
            return []
        try:
            response = await self._client.get("/models", timeout=8)
            return [ModelInfo(name=m["id"]) for m in response.json().get("data", [])]
        except (httpx.HTTPError, ValueError, KeyError):
            return []

    async def health(self) -> Health:
        if not self.configured:
            return Health(False, "Sin configurar")
        return Health(True, "Configurado") if await self.models() else Health(False, "No responde")

    async def close(self) -> None:
        await self._client.aclose()
