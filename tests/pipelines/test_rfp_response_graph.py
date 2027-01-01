"""Part 2 on a ticket: loop, limit, statuses, resume and the handoff to Part 3 (scripted model)."""
import threading

import pytest
from rfp_fakes import DRAFTS, NUBESOFT, RESPONSE, VANTEX, install, install_facts, sample, verdicts
from sqlalchemy import inspect, text
from sqlmodel import Session, create_engine

from data.pipelines.rfp_intake import service as intake
from data.pipelines.rfp_intake.models import DepartmentSection, create_tables
from data.pipelines.rfp_response import service
from data.pipelines.rfp_response.graph import MAX_ITERATIONS

NO_SLA = DRAFTS["soporte"].replace("24-hour response SLA", "quick answer")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    install_facts(monkeypatch)
    eng = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}")
    create_tables(eng)
    return eng


def claimed(engine, monkeypatch, number, **replies):
    """(ticket id, scripted model) of an analysed ticket that Part 2 just took."""
    install(monkeypatch, VANTEX if number == 1 else NUBESOFT)
    with Session(engine) as session:
        ticket_id = intake.create_ticket(session, sample(number).read_bytes(), sample(number).name, "1").ticket_id
    intake.run_intake(ticket_id, engine)
    with Session(engine) as session:
        assert service.claim(session, ticket_id).status == "drafting"
    return ticket_id, install(monkeypatch, {**RESPONSE, **replies})


def read(engine, ticket_id):
    with Session(engine) as session:
        ticket, _, sections = intake.get_ticket(session, ticket_id)
        return ticket, {s.department_id: s for s in sections}


def test_every_department_passes_and_goes_to_part_3(engine, monkeypatch):
    ticket_id, model = claimed(engine, monkeypatch, 1)
    assert service.run_response(ticket_id, engine) == "under_evaluation"
    ticket, sections = read(engine, ticket_id)
    assert set(sections) == {"seleccion", "capacitacion"}
    for department, section in sections.items():
        assert section.draft_content.strip() == DRAFTS[department].strip()
        assert section.evaluation_results["overall_pass"] and section.evaluation_results["iterations"] == 1
        assert section.evaluation_results["compliance"]["pass"] is True
    assert "write_soporte" not in model.agents_called()
    assert ticket.routing_next == "approval_queue" and ticket.status == "under_evaluation"
    with Session(engine) as session:
        [handoff] = service.pending_approvals(session)
    assert handoff["ticket_id"] == ticket_id and handoff["provisional_departments"] == []
    assert {s["department"] for s in handoff["sections"]} == {"seleccion", "capacitacion"}
    assert all(s["assigned_content"] and s["evaluation"] and s["approval_status"] == "pending"
               for s in handoff["sections"])


def test_feedback_fixes_the_second_draft(engine, monkeypatch):
    ticket_id, model = claimed(engine, monkeypatch, 2, write_soporte=[NO_SLA, DRAFTS["soporte"]])
    assert service.run_response(ticket_id, engine) == "under_evaluation"
    ticket, sections = read(engine, ticket_id)
    assert sections["soporte"].evaluation_results["iterations"] == 2
    second = model.prompts_for("write_soporte")[1]
    assert NO_SLA.strip() in second and "24-hour response SLA is not stated" in second
    assert [e["status"] for e in ticket.status_history] == [
        "analyzing", "intake_complete", "drafting", "under_evaluation", "drafting", "under_evaluation"]


def test_limit_keeps_the_last_draft_for_a_person(engine, monkeypatch):
    ticket_id, model = claimed(engine, monkeypatch, 2, write_soporte=NO_SLA)
    assert service.run_response(ticket_id, engine) == "needs_human_review"
    assert len(model.prompts_for("write_soporte")) == MAX_ITERATIONS
    ticket, sections = read(engine, ticket_id)
    section = sections["soporte"]
    assert section.generation_status == "needs_human_review" and section.draft_content.strip() == NO_SLA.strip()
    assert section.evaluation_results["compliance"]["pass"] is False
    assert section.evaluation_results["compliance"]["rule_ids"] == ["NEXOVA_SUPPORT_24H_SLA"]
    assert ticket.approval_handoff["provisional_departments"] == ["soporte"]
    assert ticket.approval_handoff["sections"][0]["assigned_content"]


def test_one_failing_department_does_not_hold_back_the_other(engine, monkeypatch):
    bad = DRAFTS["seleccion"].replace("in EUR", "in USD")
    ticket_id, model = claimed(engine, monkeypatch, 1, write_seleccion=bad)
    assert service.run_response(ticket_id, engine) == "needs_human_review"
    _, sections = read(engine, ticket_id)
    assert {d: s.generation_status for d, s in sections.items()} == {
        "seleccion": "needs_human_review", "capacitacion": "passed"}
    assert len(model.prompts_for("write_capacitacion")) == 1


def test_departments_and_evaluators_run_at_the_same_time(engine, monkeypatch):
    writers, checks = threading.Barrier(2, timeout=10), threading.Barrier(4, timeout=10)

    def together(barrier, reply):
        def answer(user):
            barrier.wait()  # breaks unless the others are running too
            return reply(user) if callable(reply) else reply
        return answer

    ticket_id, _ = claimed(engine, monkeypatch, 1,
                           write_seleccion=together(writers, DRAFTS["seleccion"]),
                           write_capacitacion=together(writers, DRAFTS["capacitacion"]),
                           relevance=together(checks, verdicts),
                           client_names=together(checks, {"client_references": []}))
    assert service.run_response(ticket_id, engine) == "under_evaluation"


def test_crash_keeps_finished_sections_and_resumes_the_rest(engine, monkeypatch):
    ticket_id, _ = claimed(engine, monkeypatch, 1)
    with Session(engine) as session:  # capacitacion had already finished when the job died
        ticket, _, sections = intake.get_ticket(session, ticket_id)
        done = next(s for s in sections if s.department_id == "capacitacion")
        done.generation_status, done.draft_content = "passed", "KEPT"
        done.evaluation_results, done.approval_status = {"overall_pass": True}, "pending"
        session.add(done)
        session.commit()
    install(monkeypatch, {**RESPONSE, "write_seleccion": RuntimeError("gateway down")})
    with pytest.raises(RuntimeError):
        service.run_response(ticket_id, engine)
    intake.record_failure(ticket_id, engine)
    ticket, _ = read(engine, ticket_id)
    assert intake.current_error(ticket) and ticket.approval_handoff is None

    model = install(monkeypatch, RESPONSE)
    assert service.run_response(ticket_id, engine) == "under_evaluation"
    ticket, sections = read(engine, ticket_id)
    assert sections["capacitacion"].draft_content == "KEPT" and ticket.pipeline_error is None
    assert "write_capacitacion" not in model.agents_called()
    assert intake.current_error(ticket) is None
    service.run_response(ticket_id, engine)  # a duplicate delivery does nothing
    assert len(model.prompts_for("write_seleccion")) == 1


def test_a_ticket_is_claimed_only_once(engine, monkeypatch):
    ticket_id, _ = claimed(engine, monkeypatch, 2)
    with Session(engine) as session:
        with pytest.raises(service.NotReadyForProposal):
            service.claim(session, ticket_id)
        assert service.claim(session, "nope") is None
        assert intake.pending_handoffs(session) == []


def test_tables_from_part_1_get_the_new_columns_and_keep_their_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    create_tables(engine)
    with Session(engine) as session:
        session.add(DepartmentSection(ticket_id="t", department_id="soporte", contact="c", extract="e"))
        session.commit()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE rfp_tickets DROP COLUMN approval_handoff"))
        connection.execute(text("ALTER TABLE rfp_department_sections DROP COLUMN generation_status"))
    create_tables(engine)
    create_tables(engine)  # safe on every start
    columns = {c["name"] for c in inspect(engine).get_columns("rfp_department_sections")}
    assert "generation_status" in columns
    assert "approval_handoff" in {c["name"] for c in inspect(engine).get_columns("rfp_tickets")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM rfp_department_sections")).scalar() == 1
