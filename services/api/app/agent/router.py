"""Sales support agent endpoints (LangGraph, Support Agent Part 1).

POST /agent/query          run the compiled graph, return {answer, trace_id, session_id}
GET  /agent/traces         most recent run traces
GET  /agent/traces/{id}    one run's trace: node order, each node's output, checkpoints, guardrail events
GET  /agent/guardrails/summary[?session_id=...]
                           how many times each guardrail fired (per failure type / guardrail / action)
GET  /agent/memory         approved memories (read-only view of the memory store)
GET  /agent/memory/audit   audit trail of every memory proposal and decision [?session_id=]

Who can do what (docs/security/owasp-top10-report.md, finding C1): every route needs a session, and who is
asking always comes from it. Each user sees the traces of their own runs; an admin sees them all, plus the
memory, its audit trail and the guardrail counters, which mix every client account.

Each request runs for ONE client account: the default one. Only an admin can choose another with
X-Nexova-Client-Id. Reuse `session_id` across turns so the agent can classify the answer to its memory
proposal: only the user who got the proposal can approve it.

No RAG or agent logic lives here: the router only invokes services/agent/graph.py and maps
its error codes to HTTP responses. The graph is imported (and so compiled) when this module
loads, so a broken graph stops the API at startup, not on the first request.
"""
import logging
import os
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.auth.audit import security_event
from app.auth.security import get_current_user, require_admin

# services/agent and data/ live at the repo root (4 levels up locally; RAG_REPO_ROOT in Docker).
_PARENTS = Path(__file__).resolve().parents
_REPO_ROOT = Path(os.environ.get("RAG_REPO_ROOT") or (_PARENTS[4] if len(_PARENTS) > 4 else "/nonexistent"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from services.agent.graph import run_agent  # noqa: E402  (compiles the graph)
from services.agent.harness.observability import session_summary  # noqa: E402
from services.agent.harness.policy import SupportSession, UnknownClientError, default_client_id  # noqa: E402
from services.agent.memory import runtime as memory_runtime  # noqa: E402
from services.agent.tracing import get_trace, list_traces  # noqa: E402

router = APIRouter(prefix="/agent", tags=["agent"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger("nexova_api.agent")

# Graph error code -> (HTTP status, message). Messages never include exception details.
_ERRORS = {
    "empty_question": (status.HTTP_422_UNPROCESSABLE_ENTITY, "The question is empty."),
    "question_too_long": (status.HTTP_422_UNPROCESSABLE_ENTITY, "The question is too long (max 1000 characters)."),
    "retrieval_failed": (status.HTTP_503_SERVICE_UNAVAILABLE, "Agent failed during retrieval."),
    "generation_failed": (status.HTTP_503_SERVICE_UNAVAILABLE, "Agent failed while generating the answer."),
}


class AgentQueryRequest(BaseModel):
    # No min_length: an empty question is routed by the graph itself (receive_question -> END).
    question: str = Field("", max_length=2000)
    session_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class AgentQueryResponse(BaseModel):
    answer: str
    trace_id: str
    session_id: str


def _is_admin(user: dict) -> bool:
    return user.get("role") == "admin"


@router.post("/query", response_model=AgentQueryResponse)
def agent_query(body: AgentQueryRequest, request: Request, user: dict = Depends(get_current_user),
                x_nexova_client_id: str | None = Header(None)) -> AgentQueryResponse:
    client_id = x_nexova_client_id or default_client_id()
    if client_id != default_client_id() and not _is_admin(user):
        security_event("access_denied", request, user_id=user["id"], needs="client_account")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't act for that client account.")
    try:
        kwargs = {"session_id": body.session_id} if body.session_id else {}
        session = SupportSession(client_id=client_id, user_id=str(user["id"]), **kwargs)
    except UnknownClientError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unknown client account.")
    record = run_agent(body.question, session=session)
    error = record.get("error")
    if error or not record.get("answer"):
        code, message = _ERRORS.get(error, (status.HTTP_500_INTERNAL_SERVER_ERROR, "The agent failed."))
        logger.warning("agent run %s failed: %s", record["trace_id"], error)
        raise HTTPException(code, f"{message} Check trace {record['trace_id']}.")
    return AgentQueryResponse(answer=record["answer"], trace_id=record["trace_id"],
                              session_id=session.session_id)


@router.get("/guardrails/summary", dependencies=[Depends(require_admin)])
def guardrail_summary(session_id: str | None = Query(None, max_length=64)):
    """{"security": n, "content": n, "structural": n, "redirects": n, "blocks": n, "by_guardrail": {...}}"""
    return session_summary(session_id)


@router.get("/memory", dependencies=[Depends(require_admin)])
def agent_memory():
    return [e.model_dump() for e in memory_runtime.store().list()]


@router.get("/memory/audit", dependencies=[Depends(require_admin)])
def agent_memory_audit(session_id: str | None = Query(None, max_length=64)):
    return memory_runtime.audit().read(session_id=session_id)


@router.get("/traces")
def agent_traces(limit: int = Query(20, ge=1, le=200), user: dict = Depends(get_current_user)):
    return list_traces(limit, user_id=None if _is_admin(user) else str(user["id"]))


@router.get("/traces/{trace_id}")
def agent_trace(trace_id: str, user: dict = Depends(get_current_user)):
    record = get_trace(trace_id)
    if record is None or not (_is_admin(user) or record.get("user_id") == str(user["id"])):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trace not found.")
    return record
