"""PostgreSQL (Supabase) tables for RFP intake. Entities follow BRIEFING section 2.3."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import DDL, JSON, Column, DateTime, Text, UniqueConstraint, event, inspect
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
    # Handoff to Part 3: every department's draft with its evaluation.
    approval_handoff: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    # Part 3: every conflict the arbitration node resolved, oldest first.
    arbitrations: Optional[list[dict[str, Any]]] = Field(default=None, sa_column=_json())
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
    # Part 2. generation_status: drafting | under_evaluation | passed | needs_human_review.
    generation_status: Optional[str] = None
    draft_content: Optional[str] = Field(default=None, sa_column=Column(Text))
    evaluation_results: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    # Part 3. approval_status: pending | approved | rejected | changes_requested.
    approval_status: Optional[str] = None
    approver: Optional[str] = None
    approved_at: Optional[datetime] = Field(default=None, sa_column=_timestamp(nullable=True))
    revisions: Optional[int] = None  # rewrites asked for by the owner or by arbitration
    commitments: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())  # what the draft promises
    pending_decision: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())  # not applied yet
    last_decision: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    job: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())  # {"id", "until"}: who is working on it


class FinalDocument(SQLModel, table=True):
    """The agreed proposal. One per ticket, written once every section is approved."""
    __tablename__ = "rfp_final_documents"

    ticket_id: str = Field(primary_key=True, foreign_key="rfp_tickets.ticket_id")
    sections: list[dict[str, Any]] = Field(sa_column=_json())  # content plus who approved it and when
    currency: Optional[str] = None
    content: str = Field(sa_column=Column(Text, nullable=False))  # Markdown for the client
    generated_at: datetime = Field(default_factory=utcnow, sa_column=_timestamp())


class TraceEvent(SQLModel, table=True):
    """One execution of one graph node, in any of the three parts."""
    __tablename__ = "rfp_trace_events"

    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_tickets.ticket_id", index=True)
    ts: datetime = Field(sa_column=_timestamp())  # when it started
    duration_ms: int
    agent: str
    department: Optional[str] = None
    outcome: str  # ok | paused | failed
    input: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())
    output: Optional[dict[str, Any]] = Field(default=None, sa_column=_json())


TABLES = [RFPMetadata.__table__, Ticket.__table__, DepartmentSection.__table__, FinalDocument.__table__,
          TraceEvent.__table__]

# Supabase publishes every table of the public schema through its web API. With row-level security on
# and no policy, only the backend (which connects as the owner) can read these client documents.
for _table in TABLES:
    event.listen(_table, "after_create", DDL("ALTER TABLE %(fullname)s ENABLE ROW LEVEL SECURITY")
                 .execute_if(dialect="postgresql"))


# create_all() never alters a table: columns added after Part 1 was deployed are listed here.
ADDED_COLUMNS = [(Ticket.__table__, Ticket.__table__.c.approval_handoff),
                 (Ticket.__table__, Ticket.__table__.c.arbitrations),
                 *((DepartmentSection.__table__, DepartmentSection.__table__.c[name]) for name in (
                     "generation_status", "revisions", "commitments", "pending_decision", "last_decision", "job"))]


def create_tables(engine) -> None:
    """Create the missing RFP tables, and add the nullable columns that older ones lack."""
    SQLModel.metadata.create_all(engine, tables=TABLES)
    existing = inspect(engine)
    for table, column in ADDED_COLUMNS:
        if column.name not in {c["name"] for c in existing.get_columns(table.name)}:
            kind = column.type.compile(engine.dialect)
            optional = "IF NOT EXISTS " if engine.dialect.name == "postgresql" else ""
            with engine.begin() as connection:
                connection.execute(DDL(f"ALTER TABLE {table.name} ADD COLUMN {optional}{column.name} {kind}"))
