"""Proveedor local (Ollama) y supervisor de su proceso, aislado dentro de la carpeta del proyecto."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import time
from typing import Any

import httpx

from ..core.config import Config
from ..core.errors import ModelError, Unavailable
from ..core.util import estimate_tokens
from .base import Completion, Health, Message, ModelInfo, OnText, Provider, Request, ToolCall

log = logging.getLogger("jarvis.ollama")


class OllamaRuntime:
    """Arranca el Ollama del proyecto si no responde ya, y lo para solo si lo arrancó él."""

    def __init__(self, config: Config):
        self._config = config
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = asyncio.Lock()

    @property
    def binary(self) -> str:
        return str(self._config.runtime_dir / "ollama" / "ollama")

    async def _responds(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                return (await client.get(f"{self._config.ollama_url}/api/version")).status_code == 200
        except httpx.HTTPError:
            return False

    async def ensure(self) -> bool:
        async with self._lock:
            if await self._responds():
                return True
            if not self._config.manage_ollama or not os.path.isfile(self.binary):
                return False
            home = self._config.runtime_dir / "ollama-home"
            home.mkdir(parents=True, exist_ok=True)
            env = {
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": str(home),  # sus claves e historial quedan aquí, no en tu carpeta personal
                "OLLAMA_HOST": self._config.ollama_url.removeprefix("http://"),
                "OLLAMA_MODELS": str(self._config.runtime_dir / "models"),
                "OLLAMA_NO_CLOUD": "1",
                "OLLAMA_NUM_PARALLEL": "1",
                "OLLAMA_MAX_LOADED_MODELS": "2",
                "OLLAMA_FLASH_ATTENTION": "1",
                "OLLAMA_NOPRUNE": "1",
            }
            self._config.logs_dir.mkdir(parents=True, exist_ok=True)
            with open(self._config.logs_dir / "ollama.log", "ab") as output:
                self._process = subprocess.Popen(
                    [self.binary, "serve"],
                    env=env,
                    stdout=output,
                    stderr=output,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
            for _ in range(60):
                if await self._responds():
                    log.info("Motor de modelos en marcha (pid %s)", self._process.pid)
                    return True
                if self._process.poll() is not None:
                    log.error("El motor de modelos terminó al arrancar (código %s)", self._process.returncode)
                    return False
                await asyncio.sleep(0.25)
            return False

    async def stop(self) -> None:
        process, self._process = self._process, None
        if process and process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                await asyncio.to_thread(process.wait, 10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)


def _wire(message: Message) -> dict[str, Any]:
    body: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        body["tool_calls"] = [{"id": c.id, "function": {"name": c.name, "arguments": c.arguments}} for c in message.tool_calls]
    if message.role == "tool":
        body["tool_name"] = message.tool_name
        body["tool_call_id"] = message.tool_call_id
    return body


class OllamaProvider(Provider):
    name = "ollama"
    local = True

    def __init__(self, base_url: str, runtime: OllamaRuntime | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._runtime = runtime
        self._client = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(None, connect=3.0), transport=transport)

    async def _ensure(self) -> None:
        if self._runtime and not await self._runtime.ensure():
            raise Unavailable(
                "El motor de modelos local no está en marcha. Ejecuta «./jarvis doctor» para ver qué falta.",
                code="model_runtime_down",
            )

    @staticmethod
    def _raise(status: int, body: str, model: str) -> None:
        try:
            detail = json.loads(body).get("error", body)
        except ValueError:
            detail = body
        if status == 404 or "not found" in str(detail):
            raise Unavailable(f"El modelo «{model}» no está descargado", code="model_missing", details={"model": model})
        raise ModelError(f"El modelo devolvió un error: {str(detail)[:300]}")

    async def complete(self, request: Request, on_text: OnText | None = None) -> Completion:
        await self._ensure()
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [_wire(m) for m in request.messages],
            "stream": True,
            "think": request.think,
            "keep_alive": f"{request.keep_alive_s}s",
            "options": {
                "num_ctx": request.num_ctx,
                "temperature": request.temperature,
                "num_predict": request.max_tokens,
            },
        }
        if request.tools:
            payload["tools"] = [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in request.tools
            ]
        if request.schema:
            payload["format"] = request.schema

        result = Completion(model=request.model, provider=self.name)
        started = time.perf_counter()
        parts: list[str] = []
        thought = 0
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code != 200:
                    self._raise(response.status_code, (await response.aread()).decode(errors="replace"), request.model)
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        self._raise(500, line, request.model)
                    message = chunk.get("message") or {}
                    if result.first_token_ms is None and any(message.get(k) for k in ("content", "thinking", "tool_calls")):
                        result.first_token_ms = int((time.perf_counter() - started) * 1000)
                    thought += len(message.get("thinking") or "")
                    if text := message.get("content"):
                        parts.append(text)
                        if on_text:
                            on_text(text)
                    for call in message.get("tool_calls") or []:
                        function = call.get("function", {})
                        arguments = function.get("arguments") or {}
                        if isinstance(arguments, str):
                            arguments = json.loads(arguments or "{}")
                        result.tool_calls.append(ToolCall(name=function.get("name", ""), arguments=arguments))
                    if chunk.get("done"):
                        result.prompt_tokens = chunk.get("prompt_eval_count") or 0
                        result.completion_tokens = chunk.get("eval_count") or 0
                        result.load_ms = (chunk.get("load_duration") or 0) // 1_000_000
                        result.truncated = chunk.get("done_reason") == "length"
                        if result.tool_calls and not parts and (writing := chunk.get("eval_duration") or 0):
                            # Una herramienta llega entera cuando ya está escrita: el primer token fue mucho antes.
                            result.first_token_ms = max(0, int((time.perf_counter() - started) * 1000) - writing // 1_000_000)
        except httpx.TransportError as error:
            raise Unavailable(f"Se perdió la conexión con el modelo local ({type(error).__name__})", code="model_connection") from error
        except json.JSONDecodeError as error:
            raise ModelError("El modelo devolvió una respuesta ilegible") from error
        result.content = "".join(parts)
        if result.truncated and request.tools and not result.tool_calls:
            # Una herramienta cortada a la mitad se descarta sin avisar: se nota en que se escribió mucho más de lo que ha llegado.
            result.cut_call = estimate_tokens(result.content + " " * thought) < result.completion_tokens / 2
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        await self._ensure()
        try:
            response = await self._client.post(
                "/api/embed",
                json={"model": model, "input": texts, "truncate": True, "keep_alive": "30m"},
                timeout=httpx.Timeout(180, connect=3.0),
            )
        except httpx.TransportError as error:
            raise Unavailable("El modelo de búsqueda semántica no responde", code="model_connection") from error
        if response.status_code != 200:
            self._raise(response.status_code, response.text, model)
        return response.json()["embeddings"]

    async def models(self) -> list[ModelInfo]:
        try:
            tags, running = await asyncio.gather(self._client.get("/api/tags", timeout=5), self._client.get("/api/ps", timeout=5))
        except httpx.HTTPError:
            return []
        loaded = {m["name"]: m.get("size", 0) for m in running.json().get("models", [])}
        return [
            ModelInfo(
                name=m["name"],
                size=m.get("size", 0),
                parameters=m.get("details", {}).get("parameter_size", ""),
                quantization=m.get("details", {}).get("quantization_level", ""),
                capabilities=m.get("capabilities") or [],
                loaded=m["name"] in loaded,
                memory=loaded.get(m["name"], 0),
            )
            for m in tags.json().get("models", [])
        ]

    async def health(self) -> Health:
        try:
            response = await self._client.get("/api/version", timeout=2)
            return Health(True, "En marcha", response.json().get("version", ""))
        except (httpx.HTTPError, ValueError):
            return Health(False, "El motor de modelos local no responde")

    async def unload(self, model: str) -> None:
        try:
            await self._client.post("/api/generate", json={"model": model, "keep_alive": 0}, timeout=15)
        except httpx.HTTPError:
            log.warning("No se pudo liberar el modelo %s", model)

    async def close(self) -> None:
        await self._client.aclose()
