"""Descarga de modelos desde el registro oficial de Ollama, pensada para conexiones lentas o inestables.

El descargador de Ollama abre muchas conexiones a la vez y en una Wi-Fi floja acaba perdiéndolas todas. Este usa
pocas, reanuda por tramos donde se quedó (incluso tras reiniciar) y verifica la huella SHA-256 antes de instalar.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import httpx

from ..core.errors import Invalid, Unavailable

REGISTRY = "https://registry.ollama.ai"
SEGMENT = 32 * 1024**2
SAVE_EVERY = 4 * 1024**2
Progress = Callable[[str, int, int], None]  # modelo, bytes hechos, bytes totales


def _reference(model: str) -> tuple[str, str]:
    name, _, tag = model.partition(":")
    if not name or any(c in name + tag for c in " \\?#") or ".." in model:
        raise Invalid(f"Nombre de modelo no válido: {model}")
    return (name if "/" in name else f"library/{name}"), tag or "latest"


def _write(path: Path, content: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content)
    temporary.replace(path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(4 * 1024**2):
            digest.update(block)
    return digest.hexdigest()


class Speed:
    """Velocidad del último minuto. La media desde el principio engaña en cuanto la conexión cambia."""

    WINDOW = 60.0

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._marks: deque[tuple[float, int]] = deque()

    def update(self, done: int) -> float:
        """Bytes por segundo, o 0 mientras no haya datos suficientes."""
        now = self._clock()
        if not self._marks or now - self._marks[-1][0] >= 1:
            self._marks.append((now, done))
        while len(self._marks) > 2 and now - self._marks[1][0] >= self.WINDOW:
            self._marks.popleft()
        since, before = self._marks[0]
        return max(0.0, (done - before) / (now - since)) if now - since >= 3 else 0.0


class ModelDownload:
    def __init__(
        self,
        models_dir: Path,
        *,
        connections: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
        max_failures: int = 40,
        pause: float = 2.0,
    ):
        self._root = models_dir
        self._connections = connections
        self._transport = transport
        self._max_failures = max_failures
        self._pause = pause

    def installed(self, model: str) -> bool:
        repo, tag = _reference(model)
        return (self._root / "manifests" / "registry.ollama.ai" / repo / tag).is_file()

    def _note(self, model: str) -> Path:
        repo, tag = _reference(model)
        return self._root / "partial" / f"{repo.replace('/', '-')}-{tag}.json"

    def partial(self, model: str) -> dict[str, int] | None:
        """Cuánto hay ya de una descarga que se quedó a medias."""
        try:
            note = json.loads(self._note(model).read_text())
            return {"done": int(note["done"]), "total": int(note["total"])}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    async def pull(self, model: str, on_progress: Progress | None = None) -> int:
        """Descarga lo que falte y devuelve el tamaño total en bytes."""
        repo, tag = _reference(model)
        note = self._note(model)
        note.parent.mkdir(parents=True, exist_ok=True)
        saved = 0.0

        def progress(done: int, total: int) -> None:
            nonlocal saved
            if time.monotonic() - saved > 5:
                saved = time.monotonic()
                _write(note, json.dumps({"model": model, "done": done, "total": total}))
            if on_progress:
                on_progress(model, done, total)

        async with httpx.AsyncClient(
            transport=self._transport, follow_redirects=True, timeout=httpx.Timeout(30, connect=20, pool=None)
        ) as client:
            raw = await self._manifest(client, repo, tag)
            manifest = json.loads(raw)
            layers = [manifest["config"], *manifest["layers"]]
            total = sum(layer["size"] for layer in layers)
            done = 0
            blobs = self._root / "blobs"
            blobs.mkdir(parents=True, exist_ok=True)
            for layer in sorted(layers, key=lambda item: item["size"]):
                digest, size = layer["digest"].split(":")[1], layer["size"]
                target = blobs / f"sha256-{digest}"
                if not (target.is_file() and target.stat().st_size == size):

                    def report(got: int, base: int = done) -> None:
                        progress(base + got, total)

                    await self._blob(client, repo, digest, size, target, report)
                done += size
                progress(done, total)
            path = self._root / "manifests" / "registry.ollama.ai" / repo / tag
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            note.unlink(missing_ok=True)
            return total

    async def _manifest(self, client: httpx.AsyncClient, repo: str, tag: str) -> bytes:
        for attempt in range(8):
            try:
                response = await client.get(
                    f"{REGISTRY}/v2/{repo}/manifests/{tag}", headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"}
                )
                if response.status_code == 404:
                    raise Invalid(f"El modelo {repo.removeprefix('library/')}:{tag} no existe en el registro de Ollama")
                response.raise_for_status()
                return response.content
            except httpx.HTTPError as error:
                if attempt == 7:
                    raise Unavailable(f"No se pudo consultar el registro de modelos: {type(error).__name__}") from None
                await asyncio.sleep(self._pause * (attempt + 1))
        raise AssertionError

    async def _blob(
        self, client: httpx.AsyncClient, repo: str, digest: str, size: int, target: Path, report: Callable[[int], None]
    ) -> None:
        part, state = target.with_name(f"{target.name}.jarvis-part"), target.with_name(f"{target.name}.jarvis-state")
        length = {n: min(SEGMENT, size - n * SEGMENT) for n in range((size + SEGMENT - 1) // SEGMENT)}
        have = dict.fromkeys(length, 0)
        if part.is_file() and part.stat().st_size == size and state.is_file():
            stored = json.loads(state.read_text())
            # Las primeras versiones guardaban solo la lista de tramos completos.
            known = dict.fromkeys(stored, SEGMENT) if isinstance(stored, list) else {int(n): got for n, got in stored.items()}
            have.update({n: min(length[n], got) for n, got in known.items() if n in length})
        else:
            with part.open("wb") as file:
                file.truncate(size)
        pending = [n for n in length if have[n] < length[n]]
        failures, unsaved = 0, 0
        handle = os.open(part, os.O_WRONLY)

        def save() -> None:
            nonlocal unsaved
            unsaved = 0
            os.fsync(handle)
            _write(state, json.dumps({n: got for n, got in have.items() if got}))

        async def worker() -> None:
            nonlocal failures, unsaved
            while pending:
                number = pending.pop(0)
                end = number * SEGMENT + length[number]
                while have[number] < length[number]:
                    start = number * SEGMENT + have[number]
                    try:
                        async with client.stream(
                            "GET", f"{REGISTRY}/v2/{repo}/blobs/sha256:{digest}", headers={"Range": f"bytes={start}-{end - 1}"}
                        ) as response:
                            if response.status_code == 200 and start > 0:
                                raise Unavailable("El servidor no permite reanudar la descarga")
                            response.raise_for_status()
                            async for chunk in response.aiter_bytes(256 * 1024):
                                chunk = chunk[: length[number] - have[number]]
                                os.pwrite(handle, chunk, number * SEGMENT + have[number])
                                have[number] += len(chunk)
                                unsaved += len(chunk)
                                failures = 0
                                if unsaved >= SAVE_EVERY:
                                    save()
                                report(sum(have.values()))
                                if have[number] >= length[number]:
                                    break
                    except httpx.HTTPError as error:
                        failures += 1
                        if failures > self._max_failures:
                            raise Unavailable(
                                f"Descarga interrumpida demasiadas veces ({type(error).__name__}). "
                                "Vuelve a intentarlo: continuará donde se quedó"
                            ) from None
                        await asyncio.sleep(min(60, self._pause * failures))

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(min(self._connections, max(1, len(pending)))):
                    group.create_task(worker())
        except* Unavailable as many:
            raise many.exceptions[0] from None
        finally:
            save()
            os.close(handle)
        if await asyncio.to_thread(_sha256, part) != digest:
            part.unlink()
            state.unlink(missing_ok=True)
            raise Unavailable("La descarga llegó dañada (la huella no coincide). Vuelve a intentarlo")
        part.rename(target)
        state.unlink(missing_ok=True)


def _printer() -> Progress:
    last, meter = 0.0, Speed()

    def show(name: str, done: int, total: int) -> None:
        nonlocal last
        speed, now = meter.update(done), time.monotonic()
        if now - last < 10 and done < total:
            return
        last = now
        left = f"{(total - done) / speed / 60:.0f} min" if speed > 1 else "—"
        print(f"{name}: {done / total:6.1%} de {total / 1e9:.2f} GB · {speed / 1e6:.2f} MB/s · quedan {left}", flush=True)

    return show


async def _main(models: list[str]) -> int:
    from ..core.config import Config

    download = ModelDownload(Config.load().runtime_dir / "models")
    for model in models:
        try:
            await download.pull(model, _printer())
        except Exception as error:
            print(f"{model}: ERROR {error}", flush=True)
            return 1
        print(f"{model}: instalado", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
