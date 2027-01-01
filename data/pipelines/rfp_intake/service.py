"""Tickets: create, run the graph for one, and read results. PostgreSQL is the source of truth."""
from __future__ import annotations

import logging
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, delete, select

from data.pipelines.rfp_intake.briefing import APPROVALS_RUNNING, ROUTING_NEXT, TicketStatus
from data.pipelines.rfp_intake.convert import UnreadableDocument
from data.pipelines.rfp_intake.models import DepartmentSection, RFPMetadata, Ticket, new_id, utcnow
from data.pipelines.rfp_intake.schemas import MetadataOutput
from data.pipelines.rfp_intake.trace import recording

logger = logging.getLogger("nexova.rfp_intake")

REPO_ROOT = Path(__file__).resolve().parents[3]
HANDOFF_VERSION = 1
# An analysis still unfinished after this long has died without reporting (e.g. the machine went
# down). Longer than the job's time limit plus its retries.
STALLED_AFTER = timedelta(minutes=45)

GENERIC_ERROR = "The process could not be completed. Try again; if it keeps failing, contact the technical team."
STALLED_ERROR = "The process stopped before finishing. Try again."


class TicketNotRetryable(Exception):
    """The ticket is finished, or its analysis is still running."""


def raw_dir() -> Path:
    return Path(os.environ.get("RFP_RAW_DIR") or REPO_ROOT / "data" / "raw" / "rfp")


def _stored(path: Path) -> str:
    """Relative to the repo, so the same row works in every container and on the host."""
    return path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else str(path)


def _event(status: TicketStatus) -> dict[str, str]:
    return {"status": status.value, "at": utcnow().isoformat()}


# --- create ------------------------------------------------------------------------------------
def create_ticket(session: Session, pdf: bytes, filename: str, uploaded_by: str | None = None) -> Ticket:
    """Store the PDF under data/raw/ and open the ticket as `analyzing`."""
    ticket_id = new_id()
    folder = raw_dir() / ticket_id
    folder.mkdir(parents=True)
    path = folder / "source.pdf"
    path.write_bytes(pdf)
    ticket = Ticket(ticket_id=ticket_id, original_filename=filename, raw_pdf_path=_stored(path),
                    uploaded_by=uploaded_by, status_history=[_event(TicketStatus.ANALYZING)])
    try:
        session.add(ticket)
        session.commit()
    except Exception:
        path.unlink()
        folder.rmdir()
        raise
    session.refresh(ticket)
    return ticket


# --- run ---------------------------------------------------------------------------------------
def run_intake(ticket_id: str, engine: Engine,
               on_registered: Callable[[Ticket, RFPMetadata], None] | None = None) -> str:
    """Run the graph for a ticket and save the result. Safe to call again: a finished ticket is
    left alone. An unexpected error is raised, for the job runner to retry.

    `on_registered` is called once per ticket, as soon as the document is known to be an RFP and its
    metadata is saved. The ticket is still `analyzing` then."""
    from data.pipelines.rfp_intake.graph import GRAPH

    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            raise LookupError(f"ticket {ticket_id} does not exist")
        if ticket.status != TicketStatus.ANALYZING:
            return ticket.status
        pdf_path = REPO_ROOT / ticket.raw_pdf_path

    markdown_path = pdf_path.with_name("document.md")
    try:
        with recording(ticket_id, engine):
            start = {"pdf_path": str(pdf_path), "markdown_path": str(markdown_path), "analyses": []}
            registered = False
            for state in GRAPH.stream(start, stream_mode="values"):  # the whole state after each step
                if "metadata" in state and not registered:
                    _register(ticket_id, engine, state, on_registered)
                    registered = True
    except UnreadableDocument as exc:
        # Not `discarded`: nobody has decided that it isn't an RFP.
        record_failure(ticket_id, engine, str(exc))
        return TicketStatus.ANALYZING
    return _save(ticket_id, engine, state, _stored(markdown_path))


def _set_metadata(rfp: RFPMetadata, state: dict[str, Any]) -> None:
    """Without metadata (a discarded document) only the readability stays."""
    meta = state.get("metadata") or {}
    for name in MetadataOutput.model_fields.keys() | {"currency"}:
        setattr(rfp, name, meta.get(name))
    day = meta.get("deadline_date")
    rfp.deadline_date = date.fromisoformat(day) if day else None
    rfp.readability = state["readability"]


def _register(ticket_id: str, engine: Engine, state: dict[str, Any],
              on_registered: Callable[[Ticket, RFPMetadata], None] | None) -> None:
    """Save who the client is before the departments' analysis, which takes minutes. A retry finds it done."""
    with Session(engine) as session:
        ticket = session.exec(select(Ticket).where(Ticket.ticket_id == ticket_id).with_for_update()).one()
        if ticket.status != TicketStatus.ANALYZING or ticket.rfp_id:
            return
        rfp = RFPMetadata()
        _set_metadata(rfp, state)
        session.add(rfp)
        session.flush()  # the ticket references this row
        ticket.rfp_id = rfp.rfp_id
        session.commit()
        if on_registered:
            on_registered(ticket, rfp)


def _save(ticket_id: str, engine: Engine, state: dict[str, Any], markdown_path: str) -> str:
    """Everything in one transaction: the ticket is never `intake_complete` without its sections."""
    with Session(engine) as session:
        ticket = session.exec(select(Ticket).where(Ticket.ticket_id == ticket_id).with_for_update()).one()
        if ticket.status != TicketStatus.ANALYZING:  # a duplicate delivery finished first
            return ticket.status
        accepted = state["classifier"]["is_rfp"]
        rfp = session.get(RFPMetadata, ticket.rfp_id) if ticket.rfp_id else RFPMetadata()
        _set_metadata(rfp, state)
        if accepted:
            rfp.departments_needed = [w["department"] for w in state["workstreams"]]
        session.add(rfp)
        session.flush()  # the ticket and the sections reference these rows

        ticket.rfp_id = rfp.rfp_id
        ticket.markdown_path = markdown_path
        ticket.classifier_result = state["classifier"]
        ticket.pipeline_error = None
        status = TicketStatus.INTAKE_COMPLETE if accepted else TicketStatus.DISCARDED
        if accepted:
            session.exec(delete(DepartmentSection).where(col(DepartmentSection.ticket_id) == ticket_id))
            by_department = {a["department"]: a for a in state["analyses"]}
            workstreams = []
            for stream in state["workstreams"]:
                analysis = by_department[stream["department"]]
                session.add(DepartmentSection(
                    ticket_id=ticket_id, department_id=stream["department"],
                    contact=analysis["suggested_contact_role"], section_refs=stream["section_refs"],
                    extract=stream["prompt_context"], key_aspects=analysis["key_aspects"],
                    figures=analysis["figures"], open_questions=analysis["open_questions"]))
                workstreams.append(analysis | {"section_refs": stream["section_refs"],
                                               "extract": stream["prompt_context"]})
            ticket.synthesis = state["synthesis"]
            ticket.routing_next = ROUTING_NEXT
            ticket.handoff = {
                "contract_version": HANDOFF_VERSION, "ticket_id": ticket_id, "rfp_id": rfp.rfp_id,
                "routing_next": ROUTING_NEXT, "metadata": state["metadata"],
                "readability": state["readability"], "workstreams": workstreams, "synthesis": state["synthesis"],
            }
        ticket.status = status.value
        ticket.status_history = [*ticket.status_history, _event(status)]
        ticket.updated_at = utcnow()
        session.commit()
    if not accepted:
        logger.info("ticket %s discarded: %s", ticket_id, state["classifier"]["reason"])
    return status.value


def is_running(ticket: Ticket) -> bool:
    """A background job still has to finish this ticket: Part 1, Part 2, or a rewrite in Part 3.
    `under_evaluation` is also where a ticket with every draft approved by the evaluators waits for
    Part 3: routing_next tells them apart."""
    if ticket.status == TicketStatus.ANALYZING:
        return True
    if ticket.status == TicketStatus.WAITING_FOR_APPROVAL:
        return ticket.routing_next == APPROVALS_RUNNING
    return (ticket.status in (TicketStatus.DRAFTING, TicketStatus.UNDER_EVALUATION)
            and ticket.routing_next == ROUTING_NEXT)


def record_failure(ticket_id: str, engine: Engine, message: str = GENERIC_ERROR) -> None:
    """Make a failed job visible on the ticket. The status doesn't change."""
    with Session(engine) as session:
        ticket = session.exec(select(Ticket).where(Ticket.ticket_id == ticket_id).with_for_update()).one_or_none()
        if ticket is None or not is_running(ticket):
            return
        ticket.pipeline_error = message
        ticket.updated_at = utcnow()
        session.commit()


def current_error(ticket: Ticket) -> str | None:
    """Why a running ticket isn't progressing, or None."""
    if not is_running(ticket):
        return None
    if ticket.pipeline_error:
        return ticket.pipeline_error
    updated = ticket.updated_at
    if updated.tzinfo is None:  # SQLite (tests) drops the time zone
        updated = updated.replace(tzinfo=utcnow().tzinfo)
    return STALLED_ERROR if utcnow() - updated > STALLED_AFTER else None


def prepare_retry(session: Session, ticket_id: str) -> Ticket | None:
    """Clear the error so its job can be queued again. None if the ticket doesn't exist."""
    ticket = session.exec(select(Ticket).where(Ticket.ticket_id == ticket_id).with_for_update()).one_or_none()
    if ticket is None:
        return None
    if current_error(ticket) is None:
        raise TicketNotRetryable
    ticket.pipeline_error = None
    ticket.updated_at = utcnow()
    session.commit()
    session.refresh(ticket)
    return ticket


# --- read --------------------------------------------------------------------------------------
def list_tickets(session: Session, limit: int = 100) -> list[tuple[Ticket, RFPMetadata | None]]:
    query = (select(Ticket, RFPMetadata).join(RFPMetadata, isouter=True)
             .order_by(col(Ticket.created_at).desc()).limit(limit))
    return [(ticket, rfp) for ticket, rfp in session.exec(query).all()]


def get_ticket(session: Session, ticket_id: str) -> tuple[Ticket, RFPMetadata | None, list[DepartmentSection]] | None:
    ticket = session.get(Ticket, ticket_id)
    if ticket is None:
        return None
    rfp = session.get(RFPMetadata, ticket.rfp_id) if ticket.rfp_id else None
    sections = session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id)
                            .order_by(col(DepartmentSection.id))).all()
    return ticket, rfp, list(sections)


def pending_handoffs(session: Session) -> list[dict[str, Any]]:
    """Part 2 starts here: completed intakes waiting for a proposal, oldest first."""
    query = (select(Ticket).where(Ticket.status == TicketStatus.INTAKE_COMPLETE.value,
                                  Ticket.routing_next == ROUTING_NEXT).order_by(col(Ticket.created_at)))
    return [t.handoff for t in session.exec(query).all() if t.handoff]
