"""Part 3 on a ticket: open the approvals, take decisions, advance the branches, publish the document.

Requests only record a decision (`decide`). A background job per department (`advance`) resumes its
branch from the checkpoint, then lets the coordinator look for conflicts or finish the ticket.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from langgraph.types import Command
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from data.pipelines.rfp_intake.briefing import (APPROVAL_QUEUE, APPROVALS_RUNNING, DEPARTMENTS, OWNER_DECISION,
                                                TicketStatus)
from data.pipelines.rfp_intake.models import DepartmentSection, FinalDocument, Ticket, TraceEvent, utcnow
from data.pipelines.rfp_intake.trace import recording
from data.pipelines.rfp_produce import arbitration, commitments, synthesizer
from data.pipelines.rfp_produce.approval import MAX_REVISIONS, Decision, InvalidDecision, actions, validate
from data.pipelines.rfp_produce.checkpointer import open_checkpointer, thread_id
from data.pipelines.rfp_produce.graph import build_branch, build_coordinator
from data.pipelines.rfp_response.service import PASSED, locked, other_clients, sections_of, set_status

# A job that died is assumed gone after this. Longer than its time limit in services/api/app/rfp/tasks.py.
JOB_LEASE = timedelta(minutes=12)
WRITING = (TicketStatus.DRAFTING.value, TicketStatus.UNDER_EVALUATION.value)


class NotReadyForApproval(Exception):
    """Part 2 hasn't handed this ticket over, or its approvals are already open."""


class DecisionConflict(Exception):
    """The section can't be decided now. The message can be shown to the owner."""


# --- state of a section and of its ticket ---------------------------------------------------------
def is_busy(section: DepartmentSection) -> bool:
    """A background job still has something to do with it, so its owner can't decide yet."""
    return bool(section.pending_decision) or section.approval_status is None or section.generation_status in WRITING


def can_decide(ticket: Ticket, section: DepartmentSection) -> bool:
    return (ticket.status == TicketStatus.WAITING_FOR_APPROVAL and section.approval_status == "pending"
            and not is_busy(section))


def available_actions(ticket: Ticket, section: DepartmentSection) -> list[str]:
    return actions(section.revisions or 0) if can_decide(ticket, section) else []


def _refresh(ticket: Ticket, sections: list[DepartmentSection]) -> None:
    """The ticket waits for approval until everything is decided. A section rejected for good then
    leaves it to a person."""
    status, routing = TicketStatus.WAITING_FOR_APPROVAL, OWNER_DECISION
    if any(is_busy(s) for s in sections) or all(s.approval_status == "approved" for s in sections):
        routing = APPROVALS_RUNNING  # with everything approved, the document is still to be written
    elif not any(s.approval_status == "pending" for s in sections):
        status, routing = TicketStatus.NEEDS_HUMAN_REVIEW, None
    set_status(ticket, status)
    ticket.routing_next = routing


# --- requests ----------------------------------------------------------------------------------------
def open_approvals(session: Session, ticket_id: str) -> list[str] | None:
    """Take a ticket that Part 2 handed over. Returns the departments to advance, None if it doesn't exist."""
    ticket = locked(session, ticket_id)
    if ticket is None:
        return None
    if ticket.routing_next != APPROVAL_QUEUE or not ticket.approval_handoff:
        raise NotReadyForApproval
    sections = sections_of(session, ticket_id)
    for section in sections:
        section.approval_status, section.revisions = None, 0
    _refresh(ticket, sections)
    session.commit()
    return [s.department_id for s in sections]


def decide(session: Session, ticket_id: str, department: str, revision: int, decision: str, actor: str,
           comment: str | None = None, requested_changes: str | None = None) -> Ticket | None:
    """Record an owner's decision for the branch to apply. None if there is no such section."""
    ticket = locked(session, ticket_id)
    sections = sections_of(session, ticket_id) if ticket else []
    section = next((s for s in sections if s.department_id == department), None)
    if section is None:
        return None
    if not can_decide(ticket, section):
        raise DecisionConflict("This section is not waiting for a decision.")
    if revision != (section.revisions or 0):  # never approve a text the owner hasn't seen
        raise DecisionConflict("The draft changed while you were reading it. Review the new version.")
    section.pending_decision = validate({"department": department, "decision": decision, "actor": actor,
                                         "comment": comment, "requested_changes": requested_changes},
                                        department, section.revisions or 0).model_dump()
    _refresh(ticket, sections)
    session.commit()
    session.refresh(ticket)
    return ticket


def unfinished(session: Session, ticket_id: str) -> list[str]:
    """Departments to advance again after a failure. With none busy, any will make the coordinator run."""
    sections = sections_of(session, ticket_id)
    return [s.department_id for s in sections if is_busy(s)] or [s.department_id for s in sections][:1]


# --- background: one department --------------------------------------------------------------------
class _Store:
    """BranchStore on PostgreSQL."""

    def __init__(self, engine: Engine, ticket_id: str, department: str):
        self.engine, self.ticket_id, self.department = engine, ticket_id, department

    def _update(self, change) -> Any:
        with Session(self.engine) as session:
            ticket = locked(session, self.ticket_id)
            sections = sections_of(session, self.ticket_id)
            section = next(s for s in sections if s.department_id == self.department)
            result = change(ticket, section)
            _refresh(ticket, sections)
            session.commit()
            return result

    def request(self) -> dict[str, Any]:
        def change(ticket: Ticket, section: DepartmentSection) -> dict[str, Any]:
            section.commitments = commitments.extract(self.department, section.draft_content)
            section.approval_status = "pending"
            evaluation, revisions = section.evaluation_results or {}, section.revisions or 0
            return {
                "ticket_id": self.ticket_id, "department": self.department,
                "owner": DEPARTMENTS[self.department].owner, "section_summary": section.draft_content[:600],
                "commitments": section.commitments,
                "evaluation_snapshot": {"passed": evaluation.get("overall_pass"),
                                        "iterations": evaluation.get("iterations")},
                "revision": revisions, "max_revisions": MAX_REVISIONS, "actions": actions(revisions)}
        return self._update(change)

    def apply(self, decision: dict[str, Any], rewrite: bool) -> None:
        def change(ticket: Ticket, section: DepartmentSection) -> None:
            verdict = decision["decision"]
            section.pending_decision = None
            section.last_decision = decision | {"at": utcnow().isoformat()}
            section.approval_status = {"approve": "approved", "request_changes": "changes_requested"}.get(
                verdict, "rejected")
            section.approver = decision["actor"] if verdict == "approve" else None
            section.approved_at = utcnow() if verdict == "approve" else None
            if rewrite:
                section.generation_status = TicketStatus.DRAFTING.value
        self._update(change)

    def revise(self, decision: dict[str, Any], revision: int) -> dict[str, Any]:
        from data.pipelines.rfp_response.graph import rewrite_section

        with Session(self.engine) as session:
            ticket = session.get(Ticket, self.ticket_id)
            section = next(s for s in sections_of(session, self.ticket_id) if s.department_id == self.department)
            if (section.revisions or 0) >= revision:  # saved just before a crash: don't write it twice
                return {"revision": revision, "draft": section.draft_content}
            metadata, previous = ticket.handoff["metadata"], section.draft_content
            stream = next(w for w in ticket.handoff["workstreams"] if w["department"] == self.department)
            others = other_clients(session, metadata.get("client_name"))

        changes_only = decision["decision"] == "request_changes"
        wanted = decision["requested_changes"] if changes_only else decision["comment"]

        def progress(department: str, stage: str) -> None:
            def change(ticket: Ticket, section: DepartmentSection) -> None:
                section.generation_status = stage
            self._update(change)

        agreed = [*(stream.get("agreed_changes") or []), wanted]
        result = rewrite_section(
            self.department, metadata, stream | {"agreed_changes": agreed}, others, progress,
            instructions=f"{wanted}\nKeep everything else as it is.", previous=previous if changes_only else None)

        def change(ticket: Ticket, section: DepartmentSection) -> None:
            section.draft_content, section.evaluation_results = result["draft"], result["evaluation"]
            section.revisions = revision
            section.approval_status = None  # until request_approval shows the new draft
            section.generation_status = (PASSED if result["evaluation"]["overall_pass"]
                                         else TicketStatus.NEEDS_HUMAN_REVIEW.value)
            # Later rewrites must keep what was agreed now.
            ticket.handoff = ticket.handoff | {"workstreams": [
                w | {"agreed_changes": agreed} if w["department"] == self.department else w
                for w in ticket.handoff["workstreams"]]}
        self._update(change)
        return {"revision": revision, "draft": result["draft"], "passed": result["evaluation"]["overall_pass"]}


def _take(engine: Engine, ticket_id: str, department: str, job_id: str) -> bool:
    """One job per branch at a time. A redelivery of the same job gets in again."""
    with Session(engine) as session:
        ticket = locked(session, ticket_id)
        if ticket is None:
            raise LookupError(f"ticket {ticket_id} does not exist")
        section = next(s for s in sections_of(session, ticket_id) if s.department_id == department)
        if ticket.status != TicketStatus.WAITING_FOR_APPROVAL:
            return False
        job = section.job
        if job and job["id"] != job_id and datetime.fromisoformat(job["until"]) > utcnow():
            return False
        section.job = {"id": job_id, "until": (utcnow() + JOB_LEASE).isoformat()}
        session.commit()
        return True


def _release(engine: Engine, ticket_id: str, department: str) -> None:
    with Session(engine) as session:
        locked(session, ticket_id)
        next(s for s in sections_of(session, ticket_id) if s.department_id == department).job = None
        session.commit()


def _pending(engine: Engine, ticket_id: str, department: str) -> dict[str, Any] | None:
    with Session(engine) as session:
        return next(s for s in sections_of(session, ticket_id) if s.department_id == department).pending_decision


def _run_branch(engine: Engine, ticket_id: str, department: str) -> None:
    """Continue the branch from its checkpoint until it waits for its owner or ends."""
    config = {"configurable": {"thread_id": thread_id(ticket_id, department)}}
    with open_checkpointer(engine) as saver:
        graph = build_branch(department, _Store(engine, ticket_id, department), saver)
        while True:
            snapshot = graph.get_state(config)
            decision = _pending(engine, ticket_id, department)
            if not snapshot.values:
                step: Any = {"ticket_id": ticket_id}
            elif snapshot.interrupts:
                if decision is None:
                    return
                step = Command(resume=decision)
            elif snapshot.next:
                step = None  # a job died between two nodes: go on from there
            elif decision is not None:
                step = {"decision": decision}  # the arbitration reopens an approved section
            else:
                return
            result = graph.invoke(step, config, durability="sync")
            for pause in result.get("__interrupt__", ()):
                if pause.value.get("error"):
                    raise InvalidDecision(pause.value["error"])


def advance(ticket_id: str, department: str, engine: Engine, job_id: str) -> list[str]:
    """Move one branch on, then the ticket. Returns the departments that now need their own job."""
    if not _take(engine, ticket_id, department, job_id):
        return []
    with recording(ticket_id, engine):
        try:
            _run_branch(engine, ticket_id, department)
        finally:
            _release(engine, ticket_id, department)
        return coordinate(ticket_id, engine)


# --- background: the whole ticket -------------------------------------------------------------------
def coordinate(ticket_id: str, engine: Engine) -> list[str]:
    """Look for conflicts among the sections that have settled, and finish the ticket when all are approved."""
    reopened: list[str] = []

    def check() -> dict[str, Any]:
        with Session(engine) as session:
            ticket = session.get(Ticket, ticket_id)
            sections = sections_of(session, ticket_id)
            return {"conflicts": _conflicts(ticket, sections),
                    "all_approved": all(s.approval_status == "approved" and not is_busy(s) for s in sections)}

    def resolve(_: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with Session(engine) as session:
            ticket = locked(session, ticket_id)
            sections = sections_of(session, ticket_id)
            resolved = []
            for conflict in _conflicts(ticket, sections):  # again, now that nobody else can change them
                steps = []
                for section in sections:
                    change = conflict["changes"].get(section.department_id)
                    if change is None or is_busy(section):
                        continue
                    last = (section.revisions or 0) >= MAX_REVISIONS
                    verdict = "reject" if last else "request_changes"
                    section.pending_decision = Decision(
                        department=section.department_id, decision=verdict, actor=conflict["arbiter"],
                        comment=conflict["resolution"], requested_changes=change,
                        conflict_id=conflict["conflict_id"]).model_dump()
                    steps.append(f"{verdict}:{section.department_id}")
                    reopened.append(section.department_id)
                if steps:
                    resolved.append(conflict | {"next": steps, "at": utcnow().isoformat()})
            ticket.arbitrations = [*(ticket.arbitrations or []), *resolved]
            _refresh(ticket, sections)
            session.commit()
            return resolved

    def publish() -> dict[str, Any] | None:
        with Session(engine) as session:
            ticket = locked(session, ticket_id)
            sections = sections_of(session, ticket_id)
            if ticket.status == TicketStatus.DONE:
                return None
            if not all(s.approval_status == "approved" and not is_busy(s) for s in sections):
                return None  # something was reopened meanwhile
            metadata, now = ticket.handoff["metadata"], utcnow()
            approved = [{"department": s.department_id, "content": s.draft_content, "approver": s.approver,
                         "approved_at": _iso(s.approved_at), "revisions": s.revisions or 0} for s in sections]
            session.add(FinalDocument(
                ticket_id=ticket_id, sections=approved, currency=metadata.get("currency"), generated_at=now,
                content=synthesizer.compose(metadata, metadata.get("currency"), approved, now)))
            set_status(ticket, TicketStatus.DONE)
            ticket.routing_next = ticket.pipeline_error = None
            session.commit()
            return {"ticket_id": ticket_id, "departments": [s["department"] for s in approved]}

    with open_checkpointer(engine) as saver:
        build_coordinator(check, resolve, publish, saver).invoke(
            {"ticket_id": ticket_id}, {"configurable": {"thread_id": thread_id(ticket_id)}}, durability="sync")
    return reopened


def _conflicts(ticket: Ticket, sections: list[DepartmentSection]) -> list[dict[str, Any]]:
    settled = {s.department_id: s.commitments for s in sections
               if s.approval_status in ("pending", "approved") and not is_busy(s) and s.commitments}
    streams = {w["department"]: w for w in ticket.handoff["workstreams"]}
    return arbitration.detect(settled, streams, ticket.handoff["metadata"])


def _iso(moment: datetime) -> str:
    return (moment if moment.tzinfo else moment.replace(tzinfo=utcnow().tzinfo)).isoformat()


# --- read --------------------------------------------------------------------------------------------
def get_document(session: Session, ticket_id: str) -> FinalDocument | None:
    return session.get(FinalDocument, ticket_id)


def get_trace(session: Session, ticket_id: str) -> list[TraceEvent]:
    """In the order the nodes started."""
    return list(session.exec(select(TraceEvent).where(TraceEvent.ticket_id == ticket_id)
                             .order_by(col(TraceEvent.ts), col(TraceEvent.id))).all())
