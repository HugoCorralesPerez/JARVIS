"""Conversaciones y mensajes."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ...core.util import slugify
from ..common import S

router = APIRouter(tags=["Chat"])


class NewConversation(BaseModel):
    agent_id: str = "jarvis"
    project_id: str | None = None
    private: bool = False
    title: str = Field("", max_length=120)


class ConversationChanges(BaseModel):
    title: str | None = Field(None, max_length=120)
    agent_id: str | None = None
    project_id: str | None = None
    private: bool | None = None
    archived: bool | None = None


class NewMessage(BaseModel):
    text: str = Field("", max_length=60_000)
    agent_id: str | None = None
    documents: list[str] = Field(default_factory=list, max_length=20)
    voice: bool = False


@router.get("/conversations")
async def conversations(s: S, text: str = "", archived: bool = False, project_id: str | None = None) -> list[dict[str, Any]]:
    return s.chat.list(text=text, archived=archived, project_id=project_id)


@router.post("/conversations", status_code=201)
async def create(s: S, body: NewConversation) -> dict[str, Any]:
    return s.chat.create(**body.model_dump())


@router.get("/conversations/{conversation_id}")
async def detail(s: S, conversation_id: str) -> dict[str, Any]:
    return s.chat.detail(conversation_id)


@router.patch("/conversations/{conversation_id}")
async def update(s: S, conversation_id: str, body: ConversationChanges) -> dict[str, Any]:
    return s.chat.update(conversation_id, body.model_dump(exclude_unset=True))


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete(s: S, conversation_id: str) -> None:
    s.chat.delete(conversation_id)


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def send(s: S, conversation_id: str, body: NewMessage) -> dict[str, Any]:
    return s.chat.send(conversation_id, body.text, agent_id=body.agent_id, documents=body.documents, voice=body.voice)


@router.post("/messages/{message_id}/regenerate")
async def regenerate(s: S, message_id: str) -> dict[str, Any]:
    return s.chat.regenerate(message_id)


@router.post("/chat/{run_id}/stop", status_code=204)
async def stop(s: S, run_id: str) -> None:
    s.chat.stop(run_id)


@router.get("/conversations/{conversation_id}/export")
async def export(s: S, conversation_id: str) -> PlainTextResponse:
    conversation = s.chat.detail(conversation_id)
    names = {a["id"]: a["name"] for a in s.agents.list()}
    lines = [f"# {conversation['title']}", ""]
    for message in conversation["items"]:
        author = "Tú" if message["role"] == "user" else names.get(message["agent_id"], "JARVIS")
        lines += [f"**{author}** · {message['created_at'][:16].replace('T', ' ')} UTC", "", message["content"], ""]
        lines += [f"[{x['n']}] {x['title']}" for x in message["meta"].get("sources", [])]
        lines.append("")
    name = f"{slugify(conversation['title'], 'conversacion', 60)}.md"
    return PlainTextResponse(
        "\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
