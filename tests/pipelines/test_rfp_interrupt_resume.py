"""Part 3 pauses for each owner and resumes from the checkpoint (scripted model, SQLite file)."""
import pytest
from rfp_fakes import DRAFTS, answer, drafted, install_facts, work
from sqlmodel import Session, create_engine

from data.pipelines.rfp_intake import service as intake
from data.pipelines.rfp_intake.models import create_tables
from data.pipelines.rfp_produce import service
from data.pipelines.rfp_produce.approval import MAX_REVISIONS, InvalidDecision
from data.pipelines.rfp_produce.checkpointer import open_checkpointer, thread_id
from data.pipelines.rfp_produce.graph import build_branch


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    install_facts(monkeypatch)
    eng = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}")
    create_tables(eng)
    return eng


def read(engine, ticket_id):
    with Session(engine) as session:
        ticket, _, sections = intake.get_ticket(session, ticket_id)
        return ticket, {s.department_id: s for s in sections}


def snapshot(engine, ticket_id, department):
    config = {"configurable": {"thread_id": thread_id(ticket_id, department)}}
    with open_checkpointer(engine) as saver:
        return build_branch(department, service._Store(engine, ticket_id, department), saver).get_state(config)


def document(engine, ticket_id):
    with Session(engine) as session:
        return service.get_document(session, ticket_id)


def agents(engine, ticket_id, department=None):
    with Session(engine) as session:
        return [e.agent for e in service.get_trace(session, ticket_id) if department in (None, e.department)]


def test_every_branch_pauses_before_approval(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 1)
    work(engine, ticket_id)
    ticket, sections = read(engine, ticket_id)
    assert ticket.status == "waiting_for_approval" and ticket.routing_next == "department_owners"
    for department, section in sections.items():
        [pause] = snapshot(engine, ticket_id, department).interrupts
        assert pause.value["department"] == department and pause.value["ticket_id"] == ticket_id
        assert pause.value["actions"] == ["approve", "request_changes", "reject"]
        assert section.approval_status == "pending" and section.approved_at is None
    assert document(engine, ticket_id) is None


def test_approve_b_while_a_is_still_interrupted(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 1)
    work(engine, ticket_id)
    answer(engine, ticket_id, "capacitacion")
    work(engine, ticket_id, "capacitacion")

    ticket, sections = read(engine, ticket_id)
    assert sections["capacitacion"].approval_status == "approved"
    assert sections["capacitacion"].approver == "Elena Vargas" and sections["capacitacion"].approved_at
    assert snapshot(engine, ticket_id, "capacitacion").next == ()  # B's branch has finished
    paused = snapshot(engine, ticket_id, "seleccion")
    assert paused.next == ("human_approval",) and len(paused.interrupts) == 1  # A's hasn't moved
    assert sections["seleccion"].approval_status == "pending"
    assert ticket.status == "waiting_for_approval" and document(engine, ticket_id) is None


def test_b_is_rewritten_and_approved_while_a_is_still_interrupted(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 1)
    work(engine, ticket_id)
    answer(engine, ticket_id, "capacitacion", "request_changes", "Offer online classes first")
    work(engine, ticket_id, "capacitacion")
    answer(engine, ticket_id, "capacitacion")
    work(engine, ticket_id, "capacitacion")
    _, sections = read(engine, ticket_id)
    assert sections["capacitacion"].approval_status == "approved" and sections["capacitacion"].revisions == 1
    assert snapshot(engine, ticket_id, "seleccion").next == ("human_approval",)


def test_resume_continues_from_the_pause_without_repeating_earlier_work(engine, monkeypatch, tmp_path):
    ticket_id, model = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    calls = len(model.calls)
    engine.dispose()

    restarted = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}")  # a new process would see only the files
    answer(restarted, ticket_id, "soporte")
    work(restarted, ticket_id, "soporte")
    ticket, sections = read(restarted, ticket_id)
    assert ticket.status == "done" and sections["soporte"].approval_status == "approved"
    assert len(model.calls) == calls  # no model ran again: neither Part 1, nor Part 2
    trace = agents(restarted, ticket_id)
    assert trace.count("classifier") == trace.count("generator") == trace.count("approval_request") == 1


def test_requested_changes_go_back_to_the_part_2_generator(engine, monkeypatch):
    better = DRAFTS["soporte"].replace("the whole team for you", "the whole team, with a named team leader")
    ticket_id, model = drafted(engine, monkeypatch, 2, write_soporte=[DRAFTS["soporte"], better])
    work(engine, ticket_id)
    answer(engine, ticket_id, "soporte", "request_changes", "Mention the named team leader")
    work(engine, ticket_id, "soporte")
    ticket, sections = read(engine, ticket_id)
    section = sections["soporte"]
    assert "named team leader" in section.draft_content and section.revisions == 1
    assert section.approval_status == "pending" and section.approver is None
    assert ticket.status == "waiting_for_approval"
    prompt = model.prompts_for("write_soporte")[1]
    assert "Mention the named team leader" in prompt and "PREVIOUS DRAFT" in prompt
    assert "Mention the named team leader" in model.prompts_for("relevance")[1]  # and it is checked


def test_rejection_starts_over_and_no_document_is_written(engine, monkeypatch):
    ticket_id, model = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    answer(engine, ticket_id, "soporte", "reject", "The tone is wrong")
    work(engine, ticket_id, "soporte")
    _, sections = read(engine, ticket_id)
    assert sections["soporte"].approval_status == "pending" and sections["soporte"].revisions == 1
    prompt = model.prompts_for("write_soporte")[1]
    assert "The tone is wrong" in prompt and "PREVIOUS DRAFT" not in prompt
    assert document(engine, ticket_id) is None


@pytest.mark.parametrize("decision, reason", [("request_changes", None), ("request_changes", "  "), ("reject", None),
                                              ("maybe", "x")])
def test_invalid_answers_never_reach_the_graph(engine, monkeypatch, decision, reason):
    ticket_id, _ = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    with pytest.raises(InvalidDecision):
        answer(engine, ticket_id, "soporte", decision, reason)
    _, sections = read(engine, ticket_id)
    assert sections["soporte"].pending_decision is None
    assert snapshot(engine, ticket_id, "soporte").next == ("human_approval",)


def test_the_graph_itself_refuses_a_bad_answer_and_stays_paused(engine, monkeypatch):
    from langgraph.types import Command

    ticket_id, _ = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    config = {"configurable": {"thread_id": thread_id(ticket_id, "soporte")}}
    with open_checkpointer(engine) as saver:
        graph = build_branch("soporte", service._Store(engine, ticket_id, "soporte"), saver)
        wrong = {"department": "seleccion", "decision": "approve", "actor": "Javier Almeida"}
        graph.invoke(Command(resume=wrong), config, durability="sync")
        [pause] = graph.get_state(config).interrupts
        assert pause.value["error"] == "The decision is for another department."
    answer(engine, ticket_id, "soporte")
    work(engine, ticket_id, "soporte")
    assert read(engine, ticket_id)[0].status == "done"


def test_a_decision_on_an_old_draft_is_refused(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    answer(engine, ticket_id, "soporte", "request_changes", "Shorter")
    with pytest.raises(service.DecisionConflict):  # still being rewritten
        answer(engine, ticket_id, "soporte")
    work(engine, ticket_id, "soporte")
    with pytest.raises(service.DecisionConflict, match="changed while you were reading"):
        answer(engine, ticket_id, "soporte", revision=0)


def test_job_that_dies_during_a_rewrite_resumes_there(engine, monkeypatch):
    replies = [DRAFTS["soporte"], RuntimeError("gateway down"), DRAFTS["soporte"]]
    ticket_id, model = drafted(engine, monkeypatch, 2, write_soporte=replies)
    work(engine, ticket_id)
    answer(engine, ticket_id, "soporte", "request_changes", "Shorter")
    with pytest.raises(RuntimeError):
        work(engine, ticket_id, "soporte")
    intake.record_failure(ticket_id, engine)
    ticket, _ = read(engine, ticket_id)
    assert intake.current_error(ticket)
    work(engine, ticket_id)
    _, sections = read(engine, ticket_id)
    assert sections["soporte"].approval_status == "pending" and sections["soporte"].revisions == 1
    assert agents(engine, ticket_id).count("approval_recorder") == 1  # the decision wasn't applied twice


def test_concurrent_tickets_do_not_share_checkpoints(engine, monkeypatch):
    first, _ = drafted(engine, monkeypatch, 2)
    second, _ = drafted(engine, monkeypatch, 2)
    assert thread_id(first, "soporte") == f"rfp-{first}:soporte" != thread_id(second, "soporte")
    work(engine, first)
    work(engine, second)
    answer(engine, first, "soporte")
    work(engine, first, "soporte")
    assert read(engine, first)[0].status == "done"
    assert read(engine, second)[0].status == "waiting_for_approval"
    assert snapshot(engine, second, "soporte").next == ("human_approval",)


def test_one_job_at_a_time_per_branch(engine, monkeypatch):
    ticket_id, _ = drafted(engine, monkeypatch, 2)
    assert service._take(engine, ticket_id, "soporte", "job-1")
    assert not service._take(engine, ticket_id, "soporte", "job-2")
    assert service._take(engine, ticket_id, "soporte", "job-1")  # the same job, delivered again


# --- iteration limit ---
def test_rewrite_limit_leaves_only_approve_or_a_final_rejection(engine, monkeypatch):
    ticket_id, model = drafted(engine, monkeypatch, 2)
    work(engine, ticket_id)
    for _ in range(MAX_REVISIONS):
        answer(engine, ticket_id, "soporte", "request_changes", "Shorter")
        work(engine, ticket_id, "soporte")
    written = len(model.prompts_for("write_soporte"))
    assert written == 1 + MAX_REVISIONS
    assert snapshot(engine, ticket_id, "soporte").interrupts[0].value["actions"] == ["approve", "reject"]
    with pytest.raises(InvalidDecision, match="can't be rewritten again"):
        answer(engine, ticket_id, "soporte", "request_changes", "Shorter")

    answer(engine, ticket_id, "soporte", "reject", "Still wrong")
    work(engine, ticket_id, "soporte")
    ticket, sections = read(engine, ticket_id)
    assert sections["soporte"].approval_status == "rejected" and len(model.prompts_for("write_soporte")) == written
    assert ticket.status == "needs_human_review" and ticket.routing_next is None
    assert document(engine, ticket_id) is None
