"""Voz: transcribir, hablar e interrumpir. El micrófono solo se atiende si lo has activado en Ajustes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..common import S

router = APIRouter(prefix="/voice", tags=["Voz"])


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    voice: str | None = None
    rate: int | None = Field(None, ge=90, le=360)
    conversation_id: str | None = None


@router.get("/status")
async def status(s: S) -> dict[str, Any]:
    return await s.voice.status()


@router.get("/voices")
async def voices(s: S) -> list[dict[str, str]]:
    return await s.voice.voices()


@router.post("/transcribe")
async def transcribe(s: S, request: Request, conversation_id: str | None = None) -> dict[str, Any]:
    return await s.voice.transcribe(await request.body(), conversation_id=conversation_id)


@router.post("/speak")
async def speak(s: S, body: Speech) -> Response:
    speech_id, audio = await s.voice.speak(body.text, voice=body.voice, rate=body.rate, conversation_id=body.conversation_id)
    if not audio:
        return Response(status_code=204)
    return Response(audio, media_type="audio/wav", headers={"X-Speech-Id": speech_id, "Cache-Control": "no-store"})


@router.post("/interrupt")
async def interrupt(s: S) -> dict[str, int]:
    return {"stopped": s.voice.interrupt()}


@router.get("/history")
async def history(s: S, limit: int = 100) -> list[dict[str, Any]]:
    return s.voice.history(min(max(limit, 1), 500))


@router.delete("/history", status_code=204)
async def clear(s: S) -> None:
    s.voice.clear_history()
