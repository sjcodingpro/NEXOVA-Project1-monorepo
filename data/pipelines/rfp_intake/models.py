"""PostgreSQL (Supabase) tables for RFP intake. Entities follow BRIEFING section 2.3."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import DDL, JSON, Column, DateTime, Text, UniqueConstraint, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from data.pipelines.rfp_intake.briefing import TicketStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def _json() -> Column:
    return Column(JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"))


def _timestamp(nullable: bool = False) -> Column:
    return Column(DateTime(timezone=True), nullable=nullable)


class RFPMetadata(SQLModel, table=True):
    """One row per processed document. A discarded document only has the readability columns."""
    __tablename__ = "rfp_metadata"

    rfp_id: str = Field(default_factory=new_id, primary_key=True)
    client_name: Optional[str] = None
    client_hq: Optional[str] = None  # briefing.ClientHQ
    client_location: Optional[str] = None
    client_contact: Optional[str] = None
    client_reference: Optional[str] = None
    services_requested: Optional[list[str]] = Field(default=None, sa_column=_json())
    scope: Optional[str] = Field(default=None, sa_column=Column(Text))
    deadline: Optional[str] = None  # as the document words it
    deadline_date: Optional[date] = None  # only when the document states a year
    deadline_type: Optional[str] = None  # proposal_due | service_start
    budget_range: Optional[str] = None
    departments_needed: Optional[list[str]] = Field(default=None, sa_column=_json())
    currency: Optional[str] = None
    readability: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    created_at: datetime = Field(default_factory=utcnow, sa_column=_timestamp())


class Ticket(SQLModel, table=True):
    __tablename__ = "rfp_tickets"

    ticket_id: str = Field(default_factory=new_id, primary_key=True)
    rfp_id: Optional[str] = Field(default=None, foreign_key="rfp_metadata.rfp_id")
    status: str = Field(default=TicketStatus.ANALYZING, index=True)
    # [{"status": ..., "at": ISO timestamp}]: when each transition happened.
    status_history: list[dict[str, Any]] = Field(default_factory=list, sa_column=_json())
    original_filename: str
    raw_pdf_path: str  # relative to the repo root
    markdown_path: Optional[str] = None
    uploaded_by: Optional[str] = None
    classifier_result: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    synthesis: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    # Set when the analysis failed. The status stays `analyzing`, because nothing was decided.
    pipeline_error: Optional[str] = None
    # Handoff to Part 2: which queue, and everything it needs without the PDF.
    routing_next: Optional[str] = Field(default=None, index=True)
    handoff: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    created_at: datetime = Field(default_factory=utcnow, sa_column=_timestamp())
    updated_at: datetime = Field(default_factory=utcnow, sa_column=_timestamp())


class DepartmentSection(SQLModel, table=True):
    __tablename__ = "rfp_department_sections"
    __table_args__ = (UniqueConstraint("ticket_id", "department_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_tickets.ticket_id", index=True)
    department_id: str
    contact: str
    section_refs: list[str] = Field(default_factory=list, sa_column=_json())
    extract: str = Field(sa_column=Column(Text, nullable=False))
    key_aspects: list[str] = Field(default_factory=list, sa_column=_json())
    figures: dict[str, Any] = Field(default_factory=dict, sa_column=_json())
    open_questions: list[str] = Field(default_factory=list, sa_column=_json())
    # Written by Parts 2 and 3. They exist now because create_all() never alters a table.
    draft_content: Optional[str] = Field(default=None, sa_column=Column(Text))
    evaluation_results: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    approval_status: Optional[str] = None
    approver: Optional[str] = None
    approved_at: Optional[datetime] = Field(default=None, sa_column=_timestamp(nullable=True))


TABLES = [RFPMetadata.__table__, Ticket.__table__, DepartmentSection.__table__]

# Supabase publishes every table of the public schema through its web API. With row-level security on
# and no policy, only the backend (which connects as the owner) can read these client documents.
for _table in TABLES:
    event.listen(_table, "after_create", DDL("ALTER TABLE %(fullname)s ENABLE ROW LEVEL SECURITY")
                 .execute_if(dialect="postgresql"))


def create_tables(engine) -> None:
    """Create the missing RFP tables. Never changes an existing one."""
    SQLModel.metadata.create_all(engine, tables=TABLES)
