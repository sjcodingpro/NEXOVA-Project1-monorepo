"""The whole intake on the BRIEFING's sample PDFs: graph, tickets and stored rows (scripted model)."""
import threading
from datetime import timedelta

import pytest
from rfp_fakes import NUBESOFT, VANTEX, VENDOR, install, sample
from sqlmodel import Session, create_engine, select

from data.pipelines.rfp_intake import service
from data.pipelines.rfp_intake.agents.orchestrator import plan_workstreams
from data.pipelines.rfp_intake.agents.synthesizer import synthesize
from data.pipelines.rfp_intake.agents.workers import WORKERS
from data.pipelines.rfp_intake.models import DepartmentSection, RFPMetadata, create_tables, utcnow


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    eng = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}")
    create_tables(eng)
    return eng


def upload(engine, number: int) -> str:
    with Session(engine) as session:
        return service.create_ticket(session, sample(number).read_bytes(), sample(number).name, "1").ticket_id


def read(engine, ticket_id):
    with Session(engine) as session:
        return service.get_ticket(session, ticket_id)


def test_pdfs_land_under_data_raw_by_default(monkeypatch):
    monkeypatch.delenv("RFP_RAW_DIR", raising=False)
    assert service.raw_dir() == service.REPO_ROOT / "data" / "raw" / "rfp"


def test_formal_rfp_completes_with_only_the_departments_it_needs(engine, monkeypatch, tmp_path):
    model = install(monkeypatch, VANTEX)
    ticket_id = upload(engine, 1)
    ticket, _, _ = read(engine, ticket_id)
    assert ticket.status == "analyzing" and (tmp_path / "raw" / ticket_id / "source.pdf").is_file()

    assert service.run_intake(ticket_id, engine) == "intake_complete"
    ticket, rfp, sections = read(engine, ticket_id)
    assert [e["status"] for e in ticket.status_history] == ["analyzing", "intake_complete"]
    assert (rfp.client_name, rfp.client_hq, rfp.currency) == ("Vantex Retail Group, S.A.", "Spain", "EUR")
    assert rfp.departments_needed == ["seleccion", "capacitacion"] == [s.department_id for s in sections]
    assert rfp.readability["gunning_fog"] is not None
    assert all(s.key_aspects and s.contact for s in sections)
    assert "soporte" not in model.agents_called()
    assert (tmp_path / "raw" / ticket_id / "document.md").is_file()

    # Workers get extracts copied from the document, and only their own.
    assert "40 participantes" in model.prompt_for("capacitacion")
    assert "40 participantes" not in model.prompt_for("seleccion")


def test_handoff_has_everything_part_2_needs(engine, monkeypatch):
    install(monkeypatch, VANTEX)
    ticket_id = upload(engine, 1)
    service.run_intake(ticket_id, engine)
    with Session(engine) as session:
        [handoff] = service.pending_handoffs(session)
    assert handoff["ticket_id"] == ticket_id and handoff["routing_next"] == "proposal_generation_queue"
    assert handoff["metadata"]["currency"] == "EUR" and handoff["synthesis"]["summary"]
    assert [w["department"] for w in handoff["workstreams"]] == ["seleccion", "capacitacion"]
    assert all(w["key_aspects"] and w["extract"] for w in handoff["workstreams"])


def test_informal_rfp_completes(engine, monkeypatch):
    install(monkeypatch, NUBESOFT)
    ticket_id = upload(engine, 2)
    assert service.run_intake(ticket_id, engine) == "intake_complete"
    ticket, rfp, sections = read(engine, ticket_id)
    assert rfp.currency == "USD" and [s.department_id for s in sections] == ["soporte"]
    assert any("only says when the service should start" in q for q in ticket.synthesis["client_questions"])


def test_non_rfp_is_discarded_before_any_other_agent_runs(engine, monkeypatch):
    model = install(monkeypatch, VENDOR)
    ticket_id = upload(engine, 3)
    assert service.run_intake(ticket_id, engine) == "discarded"
    ticket, rfp, sections = read(engine, ticket_id)
    assert model.agents_called() == ["classifier"] and sections == []
    assert ticket.classifier_result["reason"] and ticket.handoff is None and ticket.routing_next is None
    assert rfp.readability["word_count"] > 0


def test_registration_is_reported_once_while_the_ticket_is_still_analyzing(engine, monkeypatch):
    model = install(monkeypatch, VANTEX | {"orchestrator": RuntimeError("gateway down")})
    ticket_id, seen = upload(engine, 1), []

    def on_registered(ticket, rfp):
        seen.append((ticket.ticket_id, ticket.status, ticket.rfp_id == rfp.rfp_id, rfp.client_name))
        assert model.agents_called() == ["classifier", "metadata"]  # the long part hasn't started

    with pytest.raises(RuntimeError):
        service.run_intake(ticket_id, engine, on_registered)
    install(monkeypatch, VANTEX)
    assert service.run_intake(ticket_id, engine, on_registered) == "intake_complete"  # the retry
    assert seen == [(ticket_id, "analyzing", True, "Vantex Retail Group, S.A.")]


def test_discarded_document_is_never_registered(engine, monkeypatch):
    install(monkeypatch, VENDOR)
    service.run_intake(upload(engine, 3), engine, lambda *_: pytest.fail("not an RFP"))


def test_running_a_finished_ticket_again_changes_nothing(engine, monkeypatch):
    model = install(monkeypatch, VANTEX)
    ticket_id = upload(engine, 1)
    service.run_intake(ticket_id, engine)
    calls = len(model.calls)
    assert service.run_intake(ticket_id, engine) == "intake_complete"
    assert len(model.calls) == calls
    with Session(engine) as session:
        assert len(session.exec(select(DepartmentSection)).all()) == 2


def test_crash_leaves_a_retryable_ticket_with_no_partial_result(engine, monkeypatch):
    install(monkeypatch, VANTEX | {"capacitacion": RuntimeError("gateway down")})
    ticket_id = upload(engine, 1)
    with pytest.raises(RuntimeError):
        service.run_intake(ticket_id, engine)
    with Session(engine) as session, pytest.raises(service.TicketNotRetryable):
        service.prepare_retry(session, ticket_id)  # the job runner hasn't given up yet
    service.record_failure(ticket_id, engine)
    ticket, rfp, sections = read(engine, ticket_id)
    assert ticket.status == "analyzing" and service.current_error(ticket) and sections == []
    assert rfp.client_name == "Vantex Retail Group, S.A." and rfp.departments_needed is None  # known before the crash

    install(monkeypatch, VANTEX)
    with Session(engine) as session:
        assert service.prepare_retry(session, ticket_id).pipeline_error is None
    assert service.run_intake(ticket_id, engine) == "intake_complete"
    with Session(engine) as session:
        assert [r.rfp_id for r in session.exec(select(RFPMetadata)).all()] == [rfp.rfp_id]  # reused, not duplicated


def test_job_that_died_silently_is_reported_as_stalled(engine):
    ticket, _, _ = read(engine, upload(engine, 1))
    assert service.current_error(ticket) is None
    ticket.updated_at = utcnow() - timedelta(hours=1)
    assert service.current_error(ticket) == service.STALLED_ERROR


def test_unreadable_pdf_is_not_called_a_non_rfp(engine, monkeypatch):
    model = install(monkeypatch, VENDOR)
    with Session(engine) as session:
        ticket_id = service.create_ticket(session, b"%PDF-1.4 broken", "scan.pdf").ticket_id
    assert service.run_intake(ticket_id, engine) == "analyzing"
    ticket, _, _ = read(engine, ticket_id)
    assert "PDF" in ticket.pipeline_error and model.calls == []


def test_workers_run_at_the_same_time(engine, monkeypatch):
    install(monkeypatch, VANTEX)
    barrier = threading.Barrier(2, timeout=10)  # breaks unless both workers are inside at once

    def waiting(run):
        def wrapped(metadata, extract):
            barrier.wait()
            return run(metadata, extract)
        return wrapped

    for department in ("seleccion", "capacitacion"):
        monkeypatch.setitem(WORKERS, department, waiting(WORKERS[department]))
    assert service.run_intake(upload(engine, 1), engine) == "intake_complete"


def test_orchestrator_reports_departments_that_do_not_exist(monkeypatch):
    install(monkeypatch, {"orchestrator": {"workstreams": [
        {"department": "seleccion", "block_ids": ["B2", "B99"]}, {"department": "legal", "block_ids": ["B1"]}],
        "unmapped_requests": ["Payroll management"]}})
    plan = plan_workstreams("Intro\n\nHire 3 people", ["seleccion"])
    assert plan["workstreams"] == [{"department": "seleccion", "section_refs": ["B2"],
                                    "prompt_context": "Hire 3 people"}]
    assert plan["unmapped_requests"] == ["Payroll management", "Work assigned to an unknown department: legal"]


def test_synthesizer_keeps_contradictions_and_rejects_invented_figures(monkeypatch):
    model = install(monkeypatch, {"synthesizer": {
        "summary": "They will pay 1 million.",
        "by_department": [{"department": "soporte", "needs": ["Invented"]},
                          {"department": "seleccion", "needs": ["Quote 77 hours"]}],
        "contradictions": ["Selection says May; Training says June."]}})
    analysis = {"department": "seleccion", "key_aspects": ["Fill 5 roles"], "figures": {}, "open_questions": ["Q?"],
                "suggested_contact_role": "Talent Selection Operations — Javier Almeida"}
    result = synthesize({"client_name": "Acme"}, [analysis], ["Payroll"], {"complexity": "low"})
    assert result["summary"].startswith("RFP from Acme.")
    assert result["by_department"] == [{"department": "seleccion", "needs": ["Fill 5 roles"],
                                        "open_questions": ["Q?"],
                                        "contact": "Talent Selection Operations — Javier Almeida"}]
    assert result["contradictions"] == ["Selection says May; Training says June."]
    assert result["unmapped_requests"] == ["Payroll"]
    # It is told what the department contributes, and not the questions: it used to copy them as needs.
    assert "consulting hours needed" in model.prompt_for("synthesizer")
    assert "Q?" not in model.prompt_for("synthesizer")
