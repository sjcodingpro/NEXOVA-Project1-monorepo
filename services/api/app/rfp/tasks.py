"""Background jobs of the RFP workflow: they run in the Celery worker, never inside a request."""
import logging
from functools import partial

from celery.exceptions import SoftTimeLimitExceeded
from sqlmodel import Session

from app import database
from app.celery_app import MAX_ATTEMPTS, DeadLetterTask, celery_app
from app.events import bus
from app.rfp.pipeline import intake_service, produce_service, response_service
from app.rfp.schemas import RfpTicketCreatedEvent

logger = logging.getLogger("celery.app.tasks")

QUEUE_ERROR = "The process could not be started. Try again in a few minutes."


class TicketTask(DeadLetterTask):
    """A job whose first argument is the ticket id."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Retries used up: show it on the ticket, so it doesn't look as if it were still running."""
        try:
            intake_service().record_failure(args[0], database.engine)
        except Exception:
            logger.exception("%s: could not record the failure of ticket %s", self.name, args[0])
        super().on_failure(exc, task_id, args, kwargs, einfo)


def _run(task, job, ticket_id: str):
    attempt = task.request.retries + 1
    try:
        return job(ticket_id, database.engine)
    except SoftTimeLimitExceeded:
        raise  # not retried
    except Exception as exc:
        logger.warning("%s: ticket %s attempt %d/%d failed: %s: %s",
                       task.name, ticket_id, attempt, MAX_ATTEMPTS, type(exc).__name__, exc)
        raise task.retry(exc=exc, countdown=2 ** attempt)


# Several model calls each: longer than the app-wide 60 s. Keep the total for 3 attempts under
# STALLED_AFTER in data/pipelines/rfp_intake/service.py.
LIMITS = {"bind": True, "base": TicketTask, "max_retries": MAX_ATTEMPTS - 1, "soft_time_limit": 600, "time_limit": 660}


def announce_ticket(ticket, rfp) -> None:
    """Tell every open backoffice that an RFP arrived. The analysis goes on even if this fails: the ticket
    is already in PostgreSQL, and the list shows it."""
    try:
        event = RfpTicketCreatedEvent(
            ticket_id=ticket.ticket_id, rfp_id=rfp.rfp_id, client_name=rfp.client_name, client_hq=rfp.client_hq,
            services_requested=rfp.services_requested, status=ticket.status, created_at=ticket.created_at)
        bus.publish("rfp_ticket_created", event.model_dump(mode="json"))
    except Exception:
        logger.exception("rfp: could not announce ticket %s", ticket.ticket_id)


@celery_app.task(name="rfp.run_intake", **LIMITS)
def run_intake_task(self, ticket_id: str) -> str:
    """Part 1. Returns the ticket's status. An accepted RFP goes straight on to Part 2."""
    status = _run(self, partial(intake_service().run_intake, on_registered=announce_ticket), ticket_id)
    if status == "intake_complete":
        try:
            start_response(ticket_id)
        except Exception:  # the intake itself is saved: the ticket can still be started by hand
            logger.exception("rfp: could not start the proposal of ticket %s", ticket_id)
    return status


@celery_app.task(name="rfp.run_response", **LIMITS)
def run_response_task(self, ticket_id: str) -> str:
    """Part 2: drafts and evaluates the proposal sections. Returns the ticket's status. The drafts
    then go to their owners."""
    status = _run(self, response_service().run_response, ticket_id)
    try:
        start_approvals(ticket_id)
    except produce_service().NotReadyForApproval:
        pass  # this job was delivered twice
    except Exception:  # the drafts are saved: the approvals can still be opened by hand
        logger.exception("rfp: could not open the approvals of ticket %s", ticket_id)
    return status


@celery_app.task(name="rfp.advance_approval", **LIMITS)
def advance_approval_task(self, ticket_id: str, department: str) -> None:
    """Part 3: moves one department's branch on from its checkpoint, until it waits for its owner."""
    service = produce_service()
    affected = _run(self, lambda ticket, engine: service.advance(ticket, department, engine, self.request.id), ticket_id)
    for other in affected:  # sent back by the arbitration
        queue(advance_approval_task, ticket_id, other)


def start_approvals(ticket_id: str) -> bool:
    """Open the approvals of a ticket that Part 2 handed over. False if it doesn't exist."""
    with Session(database.engine) as session:
        departments = produce_service().open_approvals(session, ticket_id)
    for department in departments or ():
        queue(advance_approval_task, ticket_id, department)
    return departments is not None


def start_response(ticket_id: str):
    """Claim a ticket that Part 1 handed over and queue Part 2. None if it doesn't exist.
    Raises NotReadyForProposal, or the broker's error (also shown on the ticket)."""
    with Session(database.engine) as session:
        ticket = response_service().claim(session, ticket_id)
    if ticket is not None:
        queue(run_response_task, ticket_id)
    return ticket


def queue(task, ticket_id: str, *args: str) -> None:
    try:
        task.delay(ticket_id, *args)
    except Exception:
        intake_service().record_failure(ticket_id, database.engine, QUEUE_ERROR)
        raise
