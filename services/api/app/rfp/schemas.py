"""Responses of the /rfp endpoints."""
from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class TicketCreated(BaseModel):
    ticket_id: str
    status: str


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


class TicketDetail(TicketSummary):
    status_history: list[StatusEvent]
    classifier_result: Optional[dict[str, Any]]
    metadata: Optional[MetadataOut]
    sections: list[SectionOut]
    synthesis: Optional[dict[str, Any]]
