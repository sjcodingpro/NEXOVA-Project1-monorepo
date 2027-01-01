"""Background job for RFP intake: runs in the Celery worker, never inside the upload request."""
import logging

from celery.exceptions import SoftTimeLimitExceeded

from app import database
from app.celery_app import MAX_ATTEMPTS, DeadLetterTask, celery_app
from app.rfp.pipeline import intake_service

logger = logging.getLogger("celery.app.tasks")


class IntakeTask(DeadLetterTask):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Retries used up: show it on the ticket, so it doesn't look as if it were still running."""
        try:
            intake_service().record_failure(args[0], database.engine)
        except Exception:
            logger.exception("rfp intake: could not record the failure of ticket %s", args[0])
        super().on_failure(exc, task_id, args, kwargs, einfo)


@celery_app.task(
    bind=True,
    base=IntakeTask,
    name="rfp.run_intake",
    max_retries=MAX_ATTEMPTS - 1,
    # Several model calls: longer than the app-wide 60 s. Keep the total for 3 attempts under
    # STALLED_AFTER in data/pipelines/rfp_intake/service.py.
    soft_time_limit=600,
    time_limit=660,
)
def run_intake_task(self, ticket_id: str) -> str:
    """The message carries only the ticket id. Returns the ticket's status."""
    attempt = self.request.retries + 1
    try:
        return intake_service().run_intake(ticket_id, database.engine)
    except SoftTimeLimitExceeded:
        raise  # not retried
    except Exception as exc:
        logger.warning("rfp intake: ticket %s attempt %d/%d failed: %s: %s",
                       ticket_id, attempt, MAX_ATTEMPTS, type(exc).__name__, exc)
        raise self.retry(exc=exc, countdown=2 ** attempt)
