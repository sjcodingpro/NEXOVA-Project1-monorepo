"""Structured outputs of the agents. Model replies are validated against these before use."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


def _blank_to_none(value):
    if isinstance(value, str) and value.strip().lower() in {"", "null", "none", "n/a", "unknown", "not stated"}:
        return None
    return value


class ClassifierOutput(BaseModel):
    is_rfp: bool
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1)
    detected_departments: list[str] = Field(default_factory=list)


class MetadataOutput(BaseModel):
    client_name: Optional[str] = None
    client_hq: Optional[Literal["Spain", "Miami"]] = None
    client_location: Optional[str] = None
    client_contact: Optional[str] = None
    client_reference: Optional[str] = None
    services_requested: list[str] = Field(default_factory=list)
    scope: Optional[str] = None
    deadline: Optional[str] = None
    deadline_date: Optional[date] = None
    deadline_type: Optional[Literal["proposal_due", "service_start"]] = None
    budget_range: Optional[str] = None

    _blank = field_validator("client_name", "client_hq", "client_location", "client_contact", "client_reference",
                             "scope", "deadline", "deadline_date", "deadline_type", "budget_range",
                             mode="before")(_blank_to_none)


class WorkstreamPlan(BaseModel):
    department: str
    block_ids: list[str] = Field(default_factory=list)


class OrchestratorOutput(BaseModel):
    workstreams: list[WorkstreamPlan] = Field(default_factory=list)
    unmapped_requests: list[str] = Field(default_factory=list)


class OpenQuestion(BaseModel):
    about: str = "other"  # the figure it asks about, or "other"
    question: str


class WorkerReply(BaseModel):
    """What a worker agent returns. `workers.base` checks it and turns it into a WorkerOutput."""
    key_aspects: list[str] = Field(min_length=1)
    figures: dict[str, Optional[str]] = Field(default_factory=dict)
    open_questions: list[OpenQuestion] = Field(default_factory=list)

    @field_validator("open_questions", mode="before")
    @classmethod
    def _questions(cls, value):
        return [{"question": q} if isinstance(q, str) else q for q in value] if isinstance(value, list) else value

    @field_validator("figures", mode="before")
    @classmethod
    def _figures(cls, value):
        if not isinstance(value, dict):
            return value
        return {k: _blank_to_none(str(v) if isinstance(v, (int, float)) else v) for k, v in value.items()}


class WorkerOutput(BaseModel):
    department: str
    key_aspects: list[str]
    figures: dict[str, Optional[str]]
    open_questions: list[str]
    suggested_contact_role: str


class DepartmentNeeds(BaseModel):
    department: str
    needs: list[str] = Field(default_factory=list)


class SynthesizerReply(BaseModel):
    summary: str = Field(min_length=1)
    by_department: list[DepartmentNeeds] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
