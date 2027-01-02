"""ChatSession and the WebSocket events (docs/real-time-communication/nexova-BRIEFING.md, sections 3 and 4)."""
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

AGENT_ID = "first_line_support"
MAX_TEXT = 1000  # services/agent/nodes.py refuses longer questions


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class ChatSession(BaseModel):
    session_id: str = Field(default_factory=lambda: _id("chat"))
    agent_id: str = AGENT_ID
    user_id: str  # the client who is chatting
    client_id: str  # the company whose support this is
    status: Literal["active", "interrupted", "closed"] = "active"
    created_at: datetime = Field(default_factory=_now)


class ChatMessage(BaseModel):
    message_id: str = Field(default_factory=lambda: _id("msg"))
    role: Literal["user", "assistant"]
    content: str = ""
    status: Literal["streaming", "completed", "interrupted", "failed"] = "completed"
    created_at: datetime = Field(default_factory=_now)


class Conversation(BaseModel):
    """What is stored: the session and its messages."""
    session: ChatSession
    messages: list[ChatMessage] = []


class UserMessage(BaseModel):
    session_id: str
    text: str = Field(max_length=MAX_TEXT)


class InterruptRequested(BaseModel):
    session_id: str
    new_input: str = Field("", max_length=MAX_TEXT)  # empty: just stop


def event(name: str, session_id: str, **data: Any) -> dict[str, Any]:
    return {"event": name, "data": {"session_id": session_id, **data}}
