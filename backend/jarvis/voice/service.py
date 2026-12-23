"""Voz local: transcripción con Whisper (mlx) y habla con las voces de macOS. El audio no sale del Mac.

No existe escucha permanente. El micrófono solo lo abre el navegador cuando pulsas el botón, y únicamente si has
dado tu consentimiento en Ajustes; el servidor rechaza cualquier audio mientras ese permiso esté apagado.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

from ..core.config import Config
from ..core.db import Database
from ..core.errors import Denied, Invalid, NotFound, Unavailable
from ..core.events import EventBus
from ..core.settings import SettingsStore
from ..core.util import clip, new_id, now_iso, plain

log = logging.getLogger("jarvis.voice")

STT_MODEL = "mlx-community/whisper-large-v3-turbo-q4"
WORKER = Path(__file__).with_name("worker.py")
IDLE_S = 180  # pasado este tiempo sin uso, el modelo de voz deja libre la memoria
MAX_AUDIO = 25 * 1024**2
MAX_SECONDS = 300


def speakable(text: str) -> str:
    """Quita del Markdown lo que no se dice en voz alta."""
    text = re.sub(r"```.*?```", " (fragmento de código) ", text, flags=re.S)
    text = plain(re.sub(r"^\|.*\|$", "", text, flags=re.M))
    text = re.sub(r"https?://\S+", "enlace", text)
    text = re.sub(r"^\s{0,3}(?:[-*+]|\d+\.)\s+", "", text, flags=re.M)
    text = re.sub(r"[*`~#]+", "", text).replace("_", " ")
    return re.sub(r"\n{2,}", "\n", text).strip()


class VoiceService:
    def __init__(self, config: Config, db: Database, bus: EventBus, settings: SettingsStore):
        self._config = config
        self._db = db
        self._bus = bus
        self._settings = settings
        self._worker: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._idle: asyncio.TimerHandle | None = None
        self._speaking: dict[str, asyncio.subprocess.Process] = {}
        self._voices: list[dict[str, str]] | None = None

    # ── Estado ───────────────────────────────────────────────────────
    @property
    def _python(self) -> Path:
        return self._config.voice_env / "bin" / "python"

    def _model_path(self) -> Path | None:
        base = self._config.runtime_dir / "hf" / "hub" / f"models--{STT_MODEL.replace('/', '--')}" / "snapshots"
        ready = [p for p in base.glob("*") if (p / "config.json").exists() and any(p.glob("weights.*"))] if base.exists() else []
        return ready[0] if ready else None

    async def status(self) -> dict[str, Any]:
        problems = []
        if not self._python.exists():
            problems.append("Falta el entorno de voz: ejecuta «./jarvis setup»")
        elif self._model_path() is None:
            problems.append("Falta el modelo de transcripción: ejecuta «./jarvis setup»")
        if not shutil.which("ffmpeg", path=self._path()):
            problems.append("Falta ffmpeg para convertir el audio")
        voices = await self.voices()
        return {
            "transcription": {"ok": not problems, "problems": problems, "engine": STT_MODEL, "loaded": self._worker is not None},
            "speech": {"ok": bool(voices), "engine": "macOS", "voices": len(voices)},
            "microphone": self._settings.voice.microphone,
        }

    @staticmethod
    def _path() -> str:
        return f"{os.environ.get('PATH', '')}:/opt/homebrew/bin:/usr/local/bin"

    # ── Transcripción ────────────────────────────────────────────────
    async def transcribe(self, audio: bytes, *, conversation_id: str | None = None) -> dict[str, Any]:
        settings = self._settings.voice
        if not settings.microphone:
            raise Denied("El micrófono está desactivado. Actívalo en Ajustes > Voz si quieres usarlo", code="microphone_disabled")
        if not audio:
            raise Invalid("No ha llegado ningún audio")
        if len(audio) > MAX_AUDIO:
            raise Invalid("La grabación es demasiado larga")
        model = self._model_path()
        if not self._python.exists() or model is None:
            raise Unavailable("La transcripción no está instalada: ejecuta «./jarvis setup»", code="voice_missing")
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(dir=self._config.voice_dir) as folder:
            source, wav = Path(folder) / "entrada", Path(folder) / "audio.wav"
            source.write_bytes(audio)
            seconds = await self._convert(source, wav)
            if seconds < 0.3:
                raise Invalid("No se ha oído nada: mantén la grabación un poco más", code="no_speech")
            async with self._lock:
                result = await self._ask(
                    {"audio": str(wav), "model": str(model), "language": None if settings.language == "auto" else settings.language}
                )
        text = result["text"].strip()
        if not text:
            raise Invalid("No se ha entendido ninguna palabra", code="no_speech")
        latency = int((time.perf_counter() - started) * 1000)
        self._record(
            "stt",
            text,
            STT_MODEL,
            language=result.get("language") or "",
            audio_ms=int(seconds * 1000),
            latency_ms=latency,
            conversation_id=conversation_id,
        )
        return {"text": text, "language": result.get("language"), "seconds": round(seconds, 1), "latency_ms": latency}

    async def _convert(self, source: Path, target: Path) -> float:
        ffmpeg = shutil.which("ffmpeg", path=self._path())
        if not ffmpeg:
            raise Unavailable("Falta ffmpeg para convertir el audio", code="voice_missing")
        # Solo se aceptan formatos de audio y el protocolo de archivo: un audio manipulado no puede abrir direcciones ni otros ficheros.
        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file",
            "-format_whitelist",
            "matroska,webm,ogg,wav,mov,mp4,m4a,mp3,aac,flac",
            "-i",
            str(source),
            "-vn",
            "-t",
            str(MAX_SECONDS),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(target),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), 60)
        except TimeoutError:
            process.kill()
            raise Unavailable("La conversión del audio tardó demasiado") from None
        if process.returncode:
            log.info("ffmpeg: %s", stderr.decode(errors="replace")[:300])
            raise Invalid("El audio recibido no se puede leer", code="bad_audio")
        with wave.open(str(target)) as file:
            return file.getnframes() / file.getframerate()

    async def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        """El modelo vive en un proceso aparte que se cierra solo: así no ocupa memoria cuando no hablas."""
        if self._worker is None or self._worker.returncode is not None:
            self._worker = await asyncio.create_subprocess_exec(
                str(self._python),
                str(WORKER),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env={
                    "PATH": self._path(),
                    "HOME": str(self._config.voice_dir),
                    "HF_HOME": str(self._config.runtime_dir / "hf"),
                    "HF_HUB_OFFLINE": "1",
                    "TMPDIR": str(self._config.voice_dir),
                },
                limit=8 * 1024**2,
            )
        worker = self._worker
        assert worker.stdin and worker.stdout
        try:
            worker.stdin.write(json.dumps(request).encode() + b"\n")
            await worker.stdin.drain()
            line = await asyncio.wait_for(worker.stdout.readline(), 180)
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            await self._stop_worker()
            raise Unavailable("El transcriptor no respondió") from None
        except asyncio.CancelledError:
            await self._stop_worker()
            raise
        if not line:
            await self._stop_worker()
            raise Unavailable("El transcriptor se cerró de forma inesperada")
        reply = json.loads(line)
        if "error" in reply:
            raise Unavailable(f"No se pudo transcribir: {reply['error']}")
        self._rest()
        return reply

    def _rest(self) -> None:
        if self._idle:
            self._idle.cancel()
        loop = asyncio.get_running_loop()
        self._idle = loop.call_later(IDLE_S, lambda: loop.create_task(self._stop_worker()))

    async def _stop_worker(self) -> None:
        worker, self._worker = self._worker, None
        if worker and worker.returncode is None:
            worker.kill()
            await worker.wait()

    # ── Habla ────────────────────────────────────────────────────────
    async def voices(self) -> list[dict[str, str]]:
        if self._voices is None:
            try:
                process = await asyncio.create_subprocess_exec(
                    "/usr/bin/say", "-v", "?", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
                )
                output, _ = await asyncio.wait_for(process.communicate(), 15)
            except (OSError, TimeoutError):
                return []
            found = []
            for line in output.decode(errors="replace").splitlines():
                if match := re.match(r"^(.+?)\s+([a-z]{2,3}[_-][A-Z0-9]{2,3})\s+#\s*(.*)$", line):
                    found.append({"name": match[1].strip(), "locale": match[2].replace("-", "_"), "sample": match[3]})
            self._voices = sorted(found, key=lambda v: (not v["locale"].startswith("es"), v["locale"] != "es_ES", v["locale"], v["name"]))
        return self._voices

    async def speak(
        self, text: str, *, voice: str | None = None, rate: int | None = None, conversation_id: str | None = None
    ) -> tuple[str, bytes]:
        """Devuelve (identificador, WAV), vacío si lo cortas antes de que esté listo. El sonido lo pone el navegador."""
        spoken = clip(speakable(text), 6000, " … ")
        if not spoken:
            raise Invalid("No hay nada que leer")
        name = voice or self._settings.voice.voice
        available = await self.voices()
        if not available:
            raise Unavailable("Este sistema no tiene voces instaladas", code="voice_missing")
        if name not in {v["name"] for v in available}:
            if voice:
                raise NotFound(f"No existe la voz «{voice}»")
            name = available[0]["name"]
        speech_id, started = new_id("tts"), time.perf_counter()
        with tempfile.TemporaryDirectory(dir=self._config.voice_dir) as folder:
            target = Path(folder) / "voz.wav"
            # El texto entra por la entrada estándar: nunca se interpreta como opción ni como orden.
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/say",
                "-v",
                name,
                "-r",
                str(rate or self._settings.voice.rate),
                "--file-format=WAVE",
                "--data-format=LEI16@22050",
                "-o",
                str(target),
                "-f",
                "-",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            self._speaking[speech_id] = process
            try:
                _, stderr = await asyncio.wait_for(process.communicate(spoken.encode()), 90)
            except TimeoutError:
                process.kill()
                raise Unavailable("La voz tardó demasiado") from None
            finally:
                wanted = self._speaking.pop(speech_id, None)
            if not wanted:
                return speech_id, b""
            if process.returncode or not target.exists():
                raise Unavailable(f"macOS no pudo generar la voz: {stderr.decode(errors='replace')[:200]}")
            audio = target.read_bytes()
            with wave.open(str(target)) as file:
                duration = int(file.getnframes() / file.getframerate() * 1000)
        self._record(
            "tts",
            spoken,
            "macOS",
            voice=name,
            audio_ms=duration,
            latency_ms=int((time.perf_counter() - started) * 1000),
            conversation_id=conversation_id,
        )
        return speech_id, audio

    def interrupt(self) -> int:
        """Corta la generación de voz en curso (la reproducción la detiene la interfaz al instante)."""
        stopped = list(self._speaking.values())
        self._speaking.clear()
        for process in stopped:
            if process.returncode is None:
                process.kill()
        return len(stopped)

    # ── Historial ────────────────────────────────────────────────────
    def _record(
        self,
        kind: str,
        text: str,
        engine: str,
        *,
        voice: str = "",
        language: str = "",
        audio_ms: int,
        latency_ms: int,
        conversation_id: str | None,
    ) -> None:
        self._db.insert(
            "voice_interactions",
            {
                "id": new_id("voz"),
                "kind": kind,
                "text": text,
                "engine": engine,
                "voice": voice,
                "language": language,
                "audio_ms": audio_ms,
                "latency_ms": latency_ms,
                "conversation_id": conversation_id,
                "created_at": now_iso(),
            },
        )
        self._bus.emit(
            "voice.transcribed" if kind == "stt" else "voice.spoken", persist=False, data={"audio_ms": audio_ms, "latency_ms": latency_ms}
        )

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._db.all("SELECT * FROM voice_interactions ORDER BY created_at DESC LIMIT ?", (limit,))

    def clear_history(self) -> int:
        return self._db.execute("DELETE FROM voice_interactions")

    async def close(self) -> None:
        if self._idle:
            self._idle.cancel()
        self.interrupt()
        await self._stop_worker()
