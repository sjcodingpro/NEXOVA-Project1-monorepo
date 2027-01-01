"""/rfp endpoints and jobs: requests only queue work, tickets are readable, failures can be retried."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite://")  # app.database refuses to import without it

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests" / "pipelines"))
SAMPLE = ROOT / "docs" / "rfp" / "rfp-requests" / "nexova" / "nexova-request-1.pdf"


@pytest.fixture
def rfp(tmp_path, monkeypatch, isolated_db, make_user, auth_headers):
    import app.database as database
    import app.rfp.router as router_module
    from app.rfp.pipeline import init_rfp_db

    engine = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}", connect_args={"check_same_thread": False})
    init_rfp_db(engine)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    queued = []
    proposals = []
    monkeypatch.setattr(router_module.run_intake_task, "delay", queued.append)
    monkeypatch.setattr(router_module.run_response_task, "delay", proposals.append)
    approvals = []
    monkeypatch.setattr(router_module.advance_approval_task, "delay", lambda *args: approvals.append(args))

    monkeypatch.setattr("app.events.bus.publish", lambda name, data: "1-0")  # never the developer's Redis

    def session():
        with Session(engine) as s:
            yield s

    app = FastAPI()
    app.include_router(router_module.router)
    app.dependency_overrides[database.get_db] = session
    user_id, email, _ = make_user()
    monkeypatch.setenv("RFP_APPROVERS", f"seleccion:{email}, capacitacion:{email}")
    client = TestClient(app, headers=auth_headers(user_id))
    return SimpleNamespace(client=client, queued=queued, app=app, engine=engine, raw=tmp_path / "raw",
                           task=router_module.run_intake_task, proposals=proposals,
                           proposal_task=router_module.run_response_task, approvals=approvals,
                           approval_task=router_module.advance_approval_task)


def upload(rfp, content=None, name="request.pdf"):
    return rfp.client.post("/rfp/tickets", files={"file": (name, content or SAMPLE.read_bytes(), "application/pdf")})


def test_every_route_needs_a_session(rfp):
    anonymous = TestClient(rfp.app)
    for method, path in (("GET", "/rfp/tickets"), ("POST", "/rfp/tickets"), ("GET", "/rfp/tickets/x"),
                         ("POST", "/rfp/tickets/x/retry"), ("POST", "/rfp/tickets/x/proposal"),
                         ("POST", "/rfp/tickets/x/approvals"), ("GET", "/rfp/tickets/x/document"),
                         ("GET", "/rfp/tickets/x/document.md"), ("GET", "/rfp/tickets/x/trace"),
                         ("POST", "/rfp/tickets/x/sections/soporte/decision")):
        assert anonymous.request(method, path).status_code == 401, path


def test_upload_answers_202_with_the_analysis_only_queued(rfp):
    resp = upload(rfp, name="../../etc/Vantex RFP.pdf")
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "analyzing" and rfp.queued == [body["ticket_id"]]
    assert (rfp.raw / body["ticket_id"] / "source.pdf").read_bytes() == SAMPLE.read_bytes()
    [listed] = rfp.client.get("/rfp/tickets").json()
    assert listed["original_filename"] == "Vantex RFP.pdf" and listed["error"] is None


def test_only_pdfs_up_to_10_mb(rfp, monkeypatch):
    assert upload(rfp, b"PK\x03\x04 a docx", "request.pdf").status_code == 415
    import app.rfp.router as router_module
    monkeypatch.setattr(router_module, "MAX_PDF_BYTES", 100)
    assert upload(rfp).status_code == 413
    assert rfp.queued == [] and rfp.client.get("/rfp/tickets").json() == []


def test_finished_analysis_goes_straight_on_to_the_proposal(rfp, monkeypatch):
    from rfp_fakes import VANTEX, install

    install(monkeypatch, VANTEX)
    ticket_id = upload(rfp).json()["ticket_id"]
    assert rfp.task.apply(args=[ticket_id]).get() == "intake_complete"
    body = rfp.client.get(f"/rfp/tickets/{ticket_id}").json()
    assert body["client_name"] == "Vantex Retail Group, S.A." and body["metadata"]["currency"] == "EUR"
    assert [e["status"] for e in body["status_history"]] == ["analyzing", "intake_complete", "drafting"]
    assert rfp.proposals == [ticket_id]
    assert {s["department_id"]: s["contact"] for s in body["sections"]} == {
        "seleccion": "Talent Selection Operations — Javier Almeida", "capacitacion": "Corporate Training — Elena Vargas"}
    assert body["routing_next"] == "proposal_generation_queue"
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/retry").status_code == 409


@pytest.fixture
def no_dead_letters(monkeypatch):
    import app.celery_app as celery_module

    monkeypatch.setattr(celery_module.redis.Redis, "from_url",
                        staticmethod(lambda url: SimpleNamespace(rpush=lambda *a: None)))
    monkeypatch.setattr(celery_module.record_failure, "apply_async", lambda *a, **k: None)


def analysed(rfp, monkeypatch, **replies):
    """A ticket whose proposal is queued, with the scripted model ready to write it."""
    from rfp_fakes import RESPONSE, VANTEX, install, install_facts

    install_facts(monkeypatch)
    install(monkeypatch, {**VANTEX, **RESPONSE, **replies})
    ticket_id = upload(rfp).json()["ticket_id"]
    rfp.task.apply(args=[ticket_id]).get()
    return ticket_id


def test_proposal_job_stores_drafts_and_evaluations(rfp, monkeypatch):
    ticket_id = analysed(rfp, monkeypatch)
    assert rfp.proposal_task.apply(args=[ticket_id]).get() == "under_evaluation"
    body = rfp.client.get(f"/rfp/tickets/{ticket_id}").json()
    assert body["status"] == "waiting_for_approval"  # the drafts went straight to their owners
    assert rfp.approvals == [(ticket_id, "seleccion"), (ticket_id, "capacitacion")]
    for section in body["sections"]:
        assert section["draft_content"].startswith("## ") and section["generation_status"] == "passed"
        assert section["evaluation_results"]["overall_pass"] and section["busy"] and not section["can_decide"]
    for action in ("proposal", "approvals", "retry"):
        assert rfp.client.post(f"/rfp/tickets/{ticket_id}/{action}").status_code == 409


def test_waiting_ticket_can_be_started_by_hand_once(rfp, monkeypatch):
    import app.rfp.tasks as tasks

    def boom(ticket_id):
        raise RuntimeError("database hiccup")

    with monkeypatch.context() as patch:
        patch.setattr(tasks, "start_response", boom)
        ticket_id = analysed(rfp, monkeypatch)
    assert rfp.client.get(f"/rfp/tickets/{ticket_id}").json()["status"] == "intake_complete"
    started = rfp.client.post(f"/rfp/tickets/{ticket_id}/proposal")
    assert started.status_code == 202 and started.json()["status"] == "drafting"
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/proposal").status_code == 409
    assert rfp.proposals == [ticket_id]


def test_failed_proposal_is_visible_and_retried_as_a_proposal(rfp, monkeypatch, no_dead_letters):
    ticket_id = analysed(rfp, monkeypatch, write_seleccion=RuntimeError("secret gateway detail"))
    assert rfp.proposal_task.apply(args=[ticket_id]).failed()
    body = rfp.client.get(f"/rfp/tickets/{ticket_id}").json()
    assert body["status"] in ("drafting", "under_evaluation") and "secret" not in body["error"]
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/retry").status_code == 202
    assert rfp.proposals == [ticket_id, ticket_id] and rfp.queued == [ticket_id]


def test_failed_analysis_is_visible_and_can_be_retried(rfp, monkeypatch, no_dead_letters):
    from rfp_fakes import install

    model = install(monkeypatch, {"classifier": RuntimeError("secret gateway detail")})
    ticket_id = upload(rfp).json()["ticket_id"]
    assert rfp.task.apply(args=[ticket_id]).failed()
    assert len(model.calls) == 3
    body = rfp.client.get(f"/rfp/tickets/{ticket_id}").json()
    assert body["status"] == "analyzing" and body["error"] and "secret" not in body["error"]

    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/retry").status_code == 202
    assert rfp.queued == [ticket_id, ticket_id]
    assert rfp.client.get(f"/rfp/tickets/{ticket_id}").json()["error"] is None


def test_broker_down_returns_503_and_marks_the_ticket(rfp, monkeypatch):
    def boom(ticket_id):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(rfp.task, "delay", boom)
    assert upload(rfp).status_code == 503
    [ticket] = rfp.client.get("/rfp/tickets").json()
    assert ticket["status"] == "analyzing" and ticket["error"]


def test_unknown_ticket_is_404(rfp):
    assert rfp.client.get("/rfp/tickets/nope").status_code == 404
    assert rfp.client.post("/rfp/tickets/nope/retry").status_code == 404
    assert rfp.client.post("/rfp/tickets/nope/proposal").status_code == 404


def run_approval_jobs(rfp):
    """Run what was queued, and whatever those jobs queue."""
    while rfp.approvals:
        rfp.approval_task.apply(args=rfp.approvals.pop(0)).get()


def waiting(rfp, monkeypatch, **replies):
    """A ticket whose drafts wait for their owners."""
    from rfp_fakes import SEQUENCED_TRAINING

    ticket_id = analysed(rfp, monkeypatch, **{"write_capacitacion": SEQUENCED_TRAINING, **replies})
    rfp.proposal_task.apply(args=[ticket_id]).get()
    run_approval_jobs(rfp)
    return ticket_id


def decide(rfp, ticket_id, department, decision="approve", revision=0, **extra):
    return rfp.client.post(f"/rfp/tickets/{ticket_id}/sections/{department}/decision",
                           json={"decision": decision, "revision": revision, **extra})


def sections(rfp, ticket_id):
    return {s["department_id"]: s for s in rfp.client.get(f"/rfp/tickets/{ticket_id}").json()["sections"]}


def test_owners_approve_and_the_document_appears(rfp, monkeypatch):
    ticket_id = waiting(rfp, monkeypatch)
    before = sections(rfp, ticket_id)
    assert all(s["can_decide"] and s["actions"] == ["approve", "request_changes", "reject"] for s in before.values())
    assert before["seleccion"]["commitments"]["last_close_days"] == 30

    resp = decide(rfp, ticket_id, "capacitacion")
    assert resp.status_code == 202 and rfp.approvals == [(ticket_id, "capacitacion")]
    assert decide(rfp, ticket_id, "capacitacion").status_code == 409  # a double click
    run_approval_jobs(rfp)
    assert sections(rfp, ticket_id)["capacitacion"]["approval_status"] == "approved"
    assert sections(rfp, ticket_id)["seleccion"]["approval_status"] == "pending"
    assert rfp.client.get(f"/rfp/tickets/{ticket_id}/document").status_code == 404

    assert decide(rfp, ticket_id, "seleccion").status_code == 202
    run_approval_jobs(rfp)
    assert rfp.client.get(f"/rfp/tickets/{ticket_id}").json()["status"] == "done"
    document = rfp.client.get(f"/rfp/tickets/{ticket_id}/document").json()
    assert document["currency"] == "EUR"
    assert {s["approver"] for s in document["sections"]} == {"Javier Almeida <jane@example.com>",
                                                            "Elena Vargas <jane@example.com>"}
    download = rfp.client.get(f"/rfp/tickets/{ticket_id}/document.md")
    assert download.text == document["content"] and "attachment" in download.headers["content-disposition"]
    agents = [e["agent"] for e in rfp.client.get(f"/rfp/tickets/{ticket_id}/trace").json()]
    assert agents[0] == "pdf_converter" and agents[-1] == "document_synthesizer"


def test_only_the_owner_can_decide(rfp, monkeypatch, make_user, auth_headers):
    ticket_id = waiting(rfp, monkeypatch)
    stranger, _, _ = make_user(email="someone@example.com")
    mine = rfp.client.headers["Authorization"]
    rfp.client.headers.update(auth_headers(stranger))
    assert not sections(rfp, ticket_id)["seleccion"]["can_decide"]
    resp = decide(rfp, ticket_id, "seleccion")
    assert resp.status_code == 403 and "Javier Almeida" in resp.json()["detail"]
    rfp.client.headers["Authorization"] = mine
    monkeypatch.setenv("RFP_APPROVERS", "")  # nobody configured: nobody can
    assert decide(rfp, ticket_id, "seleccion").status_code == 403
    assert rfp.approvals == []


def test_bad_decisions_are_refused_with_a_reason(rfp, monkeypatch):
    ticket_id = waiting(rfp, monkeypatch)
    resp = decide(rfp, ticket_id, "seleccion", "request_changes")
    assert resp.status_code == 422 and resp.json()["detail"] == "Say what has to change."
    assert decide(rfp, ticket_id, "seleccion", "maybe").status_code == 422
    assert decide(rfp, ticket_id, "seleccion", revision=4).status_code == 409
    assert decide(rfp, ticket_id, "ventas").status_code == 404
    assert decide(rfp, "nope", "seleccion").status_code == 404


def test_failed_rewrite_is_visible_and_can_be_retried(rfp, monkeypatch, no_dead_letters):
    from rfp_fakes import DRAFTS

    down = RuntimeError("secret gateway detail")
    ticket_id = waiting(rfp, monkeypatch, write_seleccion=[DRAFTS["seleccion"], down, down, down, DRAFTS["seleccion"]])
    decide(rfp, ticket_id, "seleccion", "request_changes", requested_changes="Shorter")
    assert rfp.approval_task.apply(args=rfp.approvals.pop()).failed()
    body = rfp.client.get(f"/rfp/tickets/{ticket_id}").json()
    assert body["status"] == "waiting_for_approval" and body["error"] and "secret" not in body["error"]
    assert sections(rfp, ticket_id)["capacitacion"]["can_decide"]  # the other owner isn't held back
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/retry").status_code == 202
    run_approval_jobs(rfp)
    section = sections(rfp, ticket_id)["seleccion"]
    assert section["revisions"] == 1 and section["can_decide"]


def test_drafts_from_before_part_3_can_be_sent_to_their_owners(rfp, monkeypatch):
    import app.rfp.tasks as tasks

    def boom(ticket_id):
        raise RuntimeError("database hiccup")

    with monkeypatch.context() as patch:
        patch.setattr(tasks, "start_approvals", boom)
        ticket_id = analysed(rfp, monkeypatch)
        rfp.proposal_task.apply(args=[ticket_id]).get()
    assert rfp.client.get(f"/rfp/tickets/{ticket_id}").json()["status"] == "under_evaluation"
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/approvals").status_code == 202
    assert rfp.client.post(f"/rfp/tickets/{ticket_id}/approvals").status_code == 409
    assert rfp.client.post("/rfp/tickets/nope/approvals").status_code == 404
