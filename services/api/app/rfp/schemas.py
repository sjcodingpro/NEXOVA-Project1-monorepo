"""Responses of the /rfp endpoints."""
from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class TicketCreated(BaseModel):
    ticket_id: str
    status: str


class RfpTicketCreatedEvent(BaseModel):
    """Data of the `rfp_ticket_created` event (docs/real-time/nexova-BRIEFING.md, section 3)."""
    ticket_id: str
    rfp_id: str
    client_name: Optional[str]
    client_hq: Optional[str]
    services_requested: Optional[list[str]]
    status: str
    created_at: datetime


class StatusEvent(BaseModel):
    status: str
    at: datetime


class TicketSummary(BaseModel):
    ticket_id: str
    status: str
    original_filename: str
    client_name: Optional[str]
    error: Optional[str]  # set when the analysis failed or stalled; it can then be retried
    routing_next: Optional[str]
    created_at: datetime
    updated_at: datetime


class MetadataOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rfp_id: str
    client_name: Optional[str]
    client_hq: Optional[str]
    client_location: Optional[str]
    client_contact: Optional[str]
    client_reference: Optional[str]
    services_requested: Optional[list[str]]
    scope: Optional[str]
    deadline: Optional[str]
    deadline_date: Optional[date]
    deadline_type: Optional[str]
    budget_range: Optional[str]
    departments_needed: Optional[list[str]]
    currency: Optional[str]
    readability: Optional[dict[str, Any]]


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    department_id: str
    contact: str
    key_aspects: list[str]
    figures: dict[str, Optional[str]]
    open_questions: list[str]
    generation_status: Optional[str]
    draft_content: Optional[str]
    evaluation_results: Optional[dict[str, Any]]
    approval_status: Optional[str]
    approver: Optional[str]
    approved_at: Optional[datetime]
    revisions: Optional[int]
    commitments: Optional[dict[str, Any]]
    last_decision: Optional[dict[str, Any]]
    owner: str = ""
    busy: bool = False  # a background job is working on it
    actions: list[str] = []  # what can be decided now: approve | request_changes | reject
    can_decide: bool = False  # whether the signed-in user is the one who decides it


class TicketDetail(TicketSummary):
    status_history: list[StatusEvent]
    classifier_result: Optional[dict[str, Any]]
    metadata: Optional[MetadataOut]
    sections: list[SectionOut]
    synthesis: Optional[dict[str, Any]]
    arbitrations: list[dict[str, Any]]


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    revision: int  # the version the owner read
    comment: Optional[str] = Field(default=None, max_length=2000)
    requested_changes: Optional[str] = Field(default=None, max_length=2000)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ticket_id: str
    sections: list[dict[str, Any]]
    currency: Optional[str]
    content: str
    generated_at: datetime


class TraceEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ts: datetime
    duration_ms: int
    agent: str
    department: Optional[str]
    outcome: str
    input: Optional[dict[str, Any]]
    output: Optional[dict[str, Any]]
