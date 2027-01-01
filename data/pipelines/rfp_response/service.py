"""Part 2 on a ticket: take Part 1's handoff, draft and evaluate, leave the handoff for Part 3."""
from __future__ import annotations

from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from data.pipelines.rfp_intake.briefing import APPROVAL_QUEUE, DEPARTMENTS, ROUTING_NEXT, TicketStatus
from data.pipelines.rfp_intake.models import DepartmentSection, RFPMetadata, Ticket, utcnow
from data.pipelines.rfp_intake.service import is_running
from data.pipelines.rfp_intake.trace import recording

HANDOFF_VERSION = 1
PASSED = "passed"
FINISHED = (PASSED, TicketStatus.NEEDS_HUMAN_REVIEW.value)


class NotReadyForProposal(Exception):
    """Part 1 hasn't handed this ticket over, or Part 2 already took it."""


def locked(session: Session, ticket_id: str) -> Ticket | None:
    return session.exec(select(Ticket).where(Ticket.ticket_id == ticket_id).with_for_update()).one_or_none()


def sections_of(session: Session, ticket_id: str) -> list[DepartmentSection]:
    return list(session.exec(select(DepartmentSection).where(DepartmentSection.ticket_id == ticket_id)
                             .order_by(col(DepartmentSection.id))).all())


def other_clients(session: Session, client: str | None) -> list[str]:
    """Clients of other tickets: a proposal can't name them as references."""
    return [n for n in session.exec(select(RFPMetadata.client_name).distinct()).all() if n and n != client]


def set_status(ticket: Ticket, status: TicketStatus) -> None:
    ticket.updated_at = utcnow()
    if ticket.status != status:
        ticket.status = status.value
        ticket.status_history = [*ticket.status_history, {"status": status.value, "at": utcnow().isoformat()}]


def claim(session: Session, ticket_id: str) -> Ticket | None:
    """Take a ticket that Part 1 marked ready. Only one caller can. None if it doesn't exist."""
    ticket = locked(session, ticket_id)
    if ticket is None:
        return None
    if ticket.status != TicketStatus.INTAKE_COMPLETE or ticket.routing_next != ROUTING_NEXT or not ticket.handoff:
        raise NotReadyForProposal
    ticket.pipeline_error = None
    set_status(ticket, TicketStatus.DRAFTING)
    session.commit()
    session.refresh(ticket)
    return ticket


def run_response(ticket_id: str, engine: Engine) -> str:
    """Draft and evaluate every department's section of a claimed ticket. After a crash it can be
    called again: sections that had already finished are kept."""
    from data.pipelines.rfp_response.graph import build_graph

    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            raise LookupError(f"ticket {ticket_id} does not exist")
        if ticket.status == TicketStatus.ANALYZING or not is_running(ticket):
            return ticket.status
        handoff = ticket.handoff
        finished = {s.department_id for s in sections_of(session, ticket_id) if s.generation_status in FINISHED}
        others = other_clients(session, handoff["metadata"].get("client_name"))

    def progress(department: str, stage: str) -> None:
        with Session(engine) as session:
            ticket = locked(session, ticket_id)
            sections = sections_of(session, ticket_id)
            for section in sections:
                if section.department_id == department:
                    section.generation_status = stage
            drafting = any(s.generation_status == TicketStatus.DRAFTING for s in sections)
            set_status(ticket, TicketStatus.DRAFTING if drafting else TicketStatus.UNDER_EVALUATION)
            session.commit()

    def save(result: dict[str, Any]) -> None:
        with Session(engine) as session:
            ticket = locked(session, ticket_id)
            section = next(s for s in sections_of(session, ticket_id) if s.department_id == result["department"])
            section.draft_content = result["draft"]
            section.evaluation_results = result["evaluation"]
            section.generation_status = (PASSED if result["evaluation"]["overall_pass"]
                                         else TicketStatus.NEEDS_HUMAN_REVIEW.value)
            section.approval_status = "pending"
            ticket.updated_at = utcnow()
            session.commit()

    pending = [w for w in handoff["workstreams"] if w["department"] not in finished]
    if pending:
        with recording(ticket_id, engine):
            build_graph(progress, save).invoke({"metadata": handoff["metadata"], "workstreams": pending,
                                                "other_clients": others, "sections": []})
    return _hand_over(ticket_id, engine)


def _hand_over(ticket_id: str, engine: Engine) -> str:
    """Synthesis: one package with an assignment per department, provisional drafts included."""
    with Session(engine) as session:
        ticket = locked(session, ticket_id)
        if not is_running(ticket):  # a duplicate delivery finished first
            return ticket.status
        sections = sections_of(session, ticket_id)
        unfinished = [s.department_id for s in sections if s.generation_status not in FINISHED]
        if unfinished:
            raise RuntimeError(f"sections without a result: {', '.join(unfinished)}")
        provisional = [s.department_id for s in sections if s.generation_status != PASSED]
        ticket.approval_handoff = {
            "contract_version": HANDOFF_VERSION, "ticket_id": ticket_id, "rfp_id": ticket.rfp_id,
            "routing_next": APPROVAL_QUEUE, "metadata": ticket.handoff["metadata"],
            "currency": ticket.handoff["metadata"].get("currency"), "provisional_departments": provisional,
            "sections": [{
                "department": s.department_id, "owner": DEPARTMENTS[s.department_id].owner,
                "assigned_content": s.draft_content, "evaluation": s.evaluation_results,
                "status": s.generation_status, "approval_status": s.approval_status,
            } for s in sections],
        }
        ticket.routing_next = APPROVAL_QUEUE
        ticket.pipeline_error = None
        # BRIEFING has no "drafts ready" status: without provisional drafts it stays under_evaluation.
        set_status(ticket, TicketStatus.NEEDS_HUMAN_REVIEW if provisional else TicketStatus.UNDER_EVALUATION)
        session.commit()
        return ticket.status


def pending_approvals(session: Session) -> list[dict[str, Any]]:
    """Part 3 starts here: tickets whose drafts wait for their owners, oldest first."""
    query = select(Ticket).where(Ticket.routing_next == APPROVAL_QUEUE).order_by(col(Ticket.created_at))
    return [t.approval_handoff for t in session.exec(query).all() if t.approval_handoff]
