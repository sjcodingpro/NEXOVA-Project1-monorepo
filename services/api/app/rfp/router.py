"""RFP endpoints (Milestone 9): upload a PDF, follow its ticket, approve each section, get the final document.

The agents live in data/pipelines/rfp_intake, rfp_response and rfp_produce. These routes only create tickets, queue the
background job and read PostgreSQL. RFPs are confidential, so every route needs a session.
"""
import logging
from pathlib import PurePath

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlmodel import Session

from app.auth.security import get_current_user
from app.database import get_db
from app.rfp.pipeline import intake_service, produce_service, response_service
from app.rfp.approvers import approver_of
from app.rfp.schemas import (DecisionIn, DocumentOut, MetadataOut, SectionOut, TicketCreated, TicketDetail,
                             TicketSummary, TraceEventOut)
from app.rfp.tasks import (advance_approval_task, queue, run_intake_task, run_response_task, start_approvals,
                           start_response)

logger = logging.getLogger("nexova_api.rfp")

router = APIRouter(prefix="/rfp", tags=["rfp"], dependencies=[Depends(get_current_user)])

MAX_PDF_BYTES = 10 * 1024 * 1024
BROKER_DOWN = "The process could not be started. Open the ticket and try again in a few minutes."


def _service():
    try:
        return intake_service()
    except Exception as exc:
        logger.exception("RFP intake pipeline import failed")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "RFP intake is not available in this environment.") from exc


def _queue(task, ticket_id: str, *args: str) -> None:
    try:
        queue(task, ticket_id, *args)
    except Exception as exc:
        logger.exception("could not queue ticket %s", ticket_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, BROKER_DOWN) from exc


def _summary(service, ticket, rfp) -> dict:
    return {"ticket_id": ticket.ticket_id, "status": ticket.status, "original_filename": ticket.original_filename,
            "client_name": rfp.client_name if rfp else None, "error": service.current_error(ticket),
            "routing_next": ticket.routing_next,
            "created_at": ticket.created_at, "updated_at": ticket.updated_at}


@router.post("/tickets", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def upload_rfp(file: UploadFile = File(...), db: Session = Depends(get_db),
               current_user: dict = Depends(get_current_user)):
    """Store the PDF, open a ticket and queue its analysis. Answers before the analysis starts."""
    content = file.file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The PDF is larger than 10 MB.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only PDF files are accepted.")
    service = _service()
    # The name is only shown to people: the file is stored under the ticket id.
    filename = PurePath((file.filename or "").replace("\\", "/")).name[:200] or "rfp.pdf"
    ticket = service.create_ticket(db, content, filename, str(current_user["id"]))
    _queue(run_intake_task, ticket.ticket_id)
    return TicketCreated(ticket_id=ticket.ticket_id, status=ticket.status)


@router.get("/tickets", response_model=list[TicketSummary])
def list_tickets(db: Session = Depends(get_db)):
    """The 100 newest tickets."""
    service = _service()
    return [_summary(service, ticket, rfp) for ticket, rfp in service.list_tickets(db)]


def _section(ticket, section, user: dict) -> SectionOut:
    produce, out = produce_service(), SectionOut.model_validate(section)
    out.owner = produce.DEPARTMENTS[section.department_id].owner
    out.busy = ticket.status == "waiting_for_approval" and produce.is_busy(section)
    out.actions = produce.available_actions(ticket, section)
    out.can_decide = bool(out.actions) and approver_of(section.department_id) == user["email"].lower()
    return out


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: str, db: Session = Depends(get_db), current_user: dict = Depends(get_current_user)):
    service = _service()
    found = service.get_ticket(db, ticket_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    ticket, rfp, sections = found
    return TicketDetail(
        **_summary(service, ticket, rfp), status_history=ticket.status_history,
        classifier_result=ticket.classifier_result, metadata=MetadataOut.model_validate(rfp) if rfp else None,
        sections=[_section(ticket, s, current_user) for s in sections], synthesis=ticket.synthesis,
        arbitrations=ticket.arbitrations or [])


@router.post("/tickets/{ticket_id}/proposal", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def start_proposal(ticket_id: str):
    """Draft the proposal of a ticket that Part 1 left ready. New tickets start by themselves."""
    _service()
    try:
        ticket = start_response(ticket_id)
    except response_service().NotReadyForProposal as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This ticket is not waiting for a proposal.") from exc
    except Exception as exc:
        logger.exception("could not start the proposal of ticket %s", ticket_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, BROKER_DOWN) from exc
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return TicketCreated(ticket_id=ticket_id, status=ticket.status)


@router.post("/tickets/{ticket_id}/approvals", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def open_approvals(ticket_id: str):
    """Send the drafts of a ticket to their owners. New tickets do it by themselves."""
    _service()
    try:
        found = start_approvals(ticket_id)
    except produce_service().NotReadyForApproval as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This ticket has no drafts waiting for approval.") from exc
    except Exception as exc:
        logger.exception("could not open the approvals of ticket %s", ticket_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, BROKER_DOWN) from exc
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return TicketCreated(ticket_id=ticket_id, status="waiting_for_approval")


@router.post("/tickets/{ticket_id}/sections/{department}/decision", response_model=TicketCreated,
             status_code=status.HTTP_202_ACCEPTED)
def decide_section(ticket_id: str, department: str, body: DecisionIn, db: Session = Depends(get_db),
                   current_user: dict = Depends(get_current_user)):
    """An owner's decision. It is saved here, and the department's branch resumes in the background."""
    _service()
    service = produce_service()
    if department not in service.DEPARTMENTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Section not found.")
    owner = service.DEPARTMENTS[department].owner
    if approver_of(department) != current_user["email"].lower():
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Only {owner} can decide on this section.")
    try:
        ticket = service.decide(db, ticket_id, department, body.revision, body.decision,
                                f"{owner} <{current_user['email']}>", body.comment, body.requested_changes)
    except service.InvalidDecision as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    except service.DecisionConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Section not found.")
    _queue(advance_approval_task, ticket_id, department)
    return TicketCreated(ticket_id=ticket_id, status=ticket.status)


@router.get("/tickets/{ticket_id}/document", response_model=DocumentOut)
def get_document(ticket_id: str, db: Session = Depends(get_db)):
    """The final document, with who approved each section."""
    _service()
    document = produce_service().get_document(db, ticket_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This ticket has no final document yet.")
    return document


@router.get("/tickets/{ticket_id}/document.md")
def download_document(ticket_id: str, db: Session = Depends(get_db)):
    """The same document as a Markdown file, to send to the client."""
    content = get_document(ticket_id, db).content
    return Response(content, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="proposal-{ticket_id}.md"'})


@router.get("/tickets/{ticket_id}/trace", response_model=list[TraceEventOut])
def get_trace(ticket_id: str, db: Session = Depends(get_db)):
    """Which agent did what, and in what order, across the three parts."""
    service = _service()
    if service.get_ticket(db, ticket_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return produce_service().get_trace(db, ticket_id)


@router.post("/tickets/{ticket_id}/retry", response_model=TicketCreated, status_code=status.HTTP_202_ACCEPTED)
def retry_ticket(ticket_id: str, db: Session = Depends(get_db)):
    """Queue the failed or stalled job of a ticket again: its analysis, its proposal or its approvals."""
    service = _service()
    try:
        ticket = service.prepare_retry(db, ticket_id)
    except service.TicketNotRetryable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This ticket is finished or still in progress.") from exc
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    if ticket.status == "waiting_for_approval":
        for department in produce_service().unfinished(db, ticket_id):
            _queue(advance_approval_task, ticket_id, department)
    else:
        _queue(run_intake_task if ticket.status == "analyzing" else run_response_task, ticket_id)
    return TicketCreated(ticket_id=ticket_id, status=ticket.status)
