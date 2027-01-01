"""One RFP through the three parts: PDF -> analysis -> drafts -> simulated approvals -> final document.

    uv run pytest tests/pipelines/test_rfp_e2e.py -v                # scripted model, no services needed
    uv run python scripts/rfp_e2e.py                                # the same with the real model
"""
import pytest
from rfp_fakes import DRAFTS, SEQUENCED_30, answer, drafted, install_facts, work
from sqlmodel import Session, create_engine

from data.pipelines.rfp_intake import service as intake
from data.pipelines.rfp_intake.models import create_tables
from data.pipelines.rfp_produce import service


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    install_facts(monkeypatch)
    eng = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}")
    create_tables(eng)
    return eng


def test_vantex_from_pdf_to_final_document(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 1, write_capacitacion=[DRAFTS["capacitacion"], SEQUENCED_30])
    work(engine, ticket_id)  # the arbitration has the training rewritten on the way
    for department in ("capacitacion", "seleccion"):
        with Session(engine) as session:
            assert service.get_document(session, ticket_id) is None
        answer(engine, ticket_id, department)
        work(engine, ticket_id, department)

    with Session(engine) as session:
        ticket, rfp, sections = intake.get_ticket(session, ticket_id)
        document, trace = service.get_document(session, ticket_id), service.get_trace(session, ticket_id)

    # One ticket, one continuous list of statuses, all of them from the BRIEFING.
    statuses = [e["status"] for e in ticket.status_history]
    assert statuses[:2] == ["analyzing", "intake_complete"] and statuses[-2:] == ["waiting_for_approval", "done"]
    assert set(statuses[2:-2]) == {"drafting", "under_evaluation"}
    assert ticket.status == "done" and ticket.routing_next is None and ticket.rfp_id == rfp.rfp_id

    # The document has exactly the approved texts, in the client's currency.
    assert document.currency == "EUR" and document.content.startswith("# Pricing proposal for Vantex Retail Group")
    for section in sections:
        assert section.draft_content.strip() in document.content
    assert document.content.index("## Talent Selection") < document.content.index("## Corporate Training")
    assert {s["approver"] for s in document.sections} == {"Javier Almeida", "Elena Vargas"}
    assert all(s["approved_at"] for s in document.sections)

    # Every agent of the three parts is in the trace, in order, with its input and output.
    agents = [e.agent for e in trace]
    first = [agents.index(a) for a in ("pdf_converter", "classifier", "intake_orchestrator", "intake_worker",
                                       "intake_synthesizer", "generator", "compliance_evaluator", "approval_request",
                                       "arbitration", "section_reviser", "document_synthesizer")]
    assert first == sorted(first)
    assert all(e.ts and e.input is not None and e.output is not None for e in trace)
    assert [e.outcome for e in trace if e.agent == "department_owner"].count("paused") == 3


def test_running_a_finished_ticket_again_changes_nothing(engine, monkeypatch):
    ticket_id, model = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    answer(engine, ticket_id, "soporte")
    work(engine, ticket_id, "soporte")
    with Session(engine) as session:
        before = service.get_document(session, ticket_id).generated_at
    calls = len(model.calls)
    work(engine, ticket_id, "soporte")
    with Session(engine) as session:
        assert service.get_document(session, ticket_id).generated_at == before and len(model.calls) == calls
        with pytest.raises(service.NotReadyForApproval):
            service.open_approvals(session, ticket_id)
