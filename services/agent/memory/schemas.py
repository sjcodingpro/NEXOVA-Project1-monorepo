"""Typed shapes for the memory flow. Pydantic validates the model's structured output, so a
malformed proposal is rejected by code instead of being trusted."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# BRIEFING "What IS worth remembering": the only three kinds of fact this agent may keep.
MemoryKind = Literal["escalation_procedure", "client_preference", "incident_pattern"]
# Nexova's three business lines. One store, tagged by line (see docs/agent/MEMORY.md).
BusinessLine = Literal["support", "training", "headhunting"]
DecisionLabel = Literal["approve", "reject", "edit", "unclear"]

PENDING_TTL = timedelta(minutes=30)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def normalize_key(value: str) -> str:
    """'SLA: Payroll / Retail' -> 'sla:payroll:retail'. Same fact, same key, so updates replace."""
    parts = [re.sub(r"[^a-z0-9]+", "-", p.strip().lower()).strip("-") for p in re.split(r"[:/|>]", value)]
    return ":".join(p for p in parts if p)[:80]


class MemoryProposal(BaseModel):
    """What the model suggests remembering. A suggestion only: nothing is written from this."""
    kind: MemoryKind
    fact: str = Field(min_length=10, max_length=300)
    reason: str = Field(default="", max_length=300)
    topic_key: str = Field(min_length=2, max_length=80)
    business_line: BusinessLine = "support"
    client: str | None = Field(default=None, max_length=80)

    @field_validator("fact", "reason")
    @classmethod
    def _one_line(cls, v: str) -> str:
        return re.sub(r"\s+", " ", v).strip()

    @field_validator("topic_key")
    @classmethod
    def _key(cls, v: str) -> str:
        key = normalize_key(v)
        if not key:
            raise ValueError("topic_key is empty after normalisation")
        return key


class TurnOutput(BaseModel):
    """The one structured object the model returns per turn."""
    reply: str
    memory_proposal: MemoryProposal | None = None


class MemoryEntry(BaseModel):
    """An approved fact in the persistent store."""
    memory_id: str = Field(default_factory=lambda: f"mem-{uuid.uuid4().hex[:10]}")
    kind: MemoryKind
    fact: str
    topic_key: str
    business_line: BusinessLine = "support"
    client: str | None = None
    approved_by: str                       # user who approved (BRIEFING: Roberto's support agents)
    session_id: str
    proposal_id: str
    created_at: str = Field(default_factory=lambda: iso(utcnow()))
    updated_at: str = Field(default_factory=lambda: iso(utcnow()))
    last_used_at: str | None = None
    use_count: int = 0
    revision: int = 1                      # bumped when an approved update replaces the same topic_key
    previous_fact: str | None = None       # what the last revision replaced (visible, never silent)


class PendingProposal(BaseModel):
    """The single open proposal of a session."""
    proposal_id: str = Field(default_factory=lambda: f"prop-{uuid.uuid4().hex[:10]}")
    session_id: str
    user_id: str
    proposal: MemoryProposal
    origin_message: str
    replaces_fact: str | None = None       # existing memory this would overwrite, shown to the user
    created_at: str = Field(default_factory=lambda: iso(utcnow()))
    expires_at: str = Field(default_factory=lambda: iso(utcnow() + PENDING_TTL))

    def expired(self, now: datetime | None = None) -> bool:
        return (now or utcnow()) >= parse_iso(self.expires_at)


class Decision(BaseModel):
    """Classifier output for the user's message that follows a proposal."""
    label: DecisionLabel
    confidence: float = Field(ge=0, le=1)
    edited_fact: str | None = None
    remainder: str = ""                    # the rest of the message, answered as a normal question
    evidence: str = ""                     # which cue decided it (for the audit trail)
