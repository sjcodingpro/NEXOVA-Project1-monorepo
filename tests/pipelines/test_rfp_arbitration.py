"""BRIEFING section 7: each trigger, its fixed arbiter and its rule. No model decides."""
import pytest
from rfp_fakes import (DRAFTS, NUBESOFT, SEQUENCED_30, SEQUENCED_TRAINING, VANTEX, answer, drafted,
                       install_facts, work)
from sqlmodel import Session, create_engine

from data.pipelines.rfp_intake import service as intake
from data.pipelines.rfp_intake.models import create_tables
from data.pipelines.rfp_produce import service
from data.pipelines.rfp_produce.approval import MAX_REVISIONS
from data.pipelines.rfp_produce.arbitration import detect
from data.pipelines.rfp_produce.commitments import extract

SPAIN, MIAMI = {"client_hq": "Spain"}, {"client_hq": "Miami"}
STREAMS = {"seleccion": VANTEX["seleccion"], "capacitacion": VANTEX["capacitacion"], "soporte": NUBESOFT["soporte"]}


def conflicts(metadata, streams=STREAMS, **drafts):
    return detect({d: extract(d, text) for d, text in drafts.items()}, streams, metadata)


def test_consistent_sections_have_no_conflict():
    assert conflicts(SPAIN, seleccion=DRAFTS["seleccion"], capacitacion=SEQUENCED_TRAINING) == []
    assert conflicts(SPAIN, seleccion=DRAFTS["seleccion"], capacitacion=SEQUENCED_30) == []
    assert conflicts(MIAMI, soporte=DRAFTS["soporte"]) == []


def test_currency_mismatch_goes_to_marcos():
    wrong = SEQUENCED_TRAINING.replace("in EUR", "in USD")
    [conflict] = conflicts(SPAIN, seleccion=DRAFTS["seleccion"], capacitacion=wrong)
    assert conflict["conflict_id"] == "currency-mismatch" and conflict["arbiter"] == "Marcos Ibáñez"
    assert conflict["departments"] == ["capacitacion"] and "EUR" in conflict["changes"]["capacitacion"]


def test_missing_sla_goes_to_roberto():
    [conflict] = conflicts(MIAMI, soporte=DRAFTS["soporte"].replace("24-hour response SLA", "quick answer"))
    assert conflict["conflict_id"] == "support-sla-missing" and conflict["arbiter"] == "Roberto Díaz"


def test_missing_sla_with_contradictory_staffing_goes_to_marcos():
    hiring = DRAFTS["seleccion"].replace("in EUR", "in USD").replace("5 mid-management positions", "20 support agents")
    [conflict] = conflicts(MIAMI, soporte=DRAFTS["soporte"].replace("24-hour response SLA", "quick answer"),
                           seleccion=hiring)
    assert conflict["conflict_id"] == "support-sla-missing" and conflict["arbiter"] == "Marcos Ibáñez"


@pytest.mark.parametrize("line", ["", "- Training starts within 2 weeks of signing.\n",
                                  "- Training starts after the selection closes, 20 business days after signing.\n"])
def test_training_before_the_hires_goes_to_marcos(line):
    training = DRAFTS["capacitacion"].replace("### Pricing", line + "\n### Pricing")
    [conflict] = conflicts(SPAIN, seleccion=DRAFTS["seleccion"], capacitacion=training)
    assert conflict["conflict_id"] == "ttc-vs-training-window" and conflict["arbiter"] == "Marcos Ibáñez"
    assert list(conflict["changes"]) == ["capacitacion"] and "30 business days" in conflict["changes"]["capacitacion"]


def test_selection_must_first_commit_a_realistic_date():
    rushed = DRAFTS["seleccion"].replace("30 business days", "10 business days")
    [conflict] = conflicts(SPAIN, seleccion=rushed, capacitacion=DRAFTS["capacitacion"])
    assert list(conflict["changes"]) == ["seleccion"] and "15 business days" in conflict["changes"]["seleccion"]


def test_training_for_other_people_is_not_a_conflict():
    other = {**STREAMS, "capacitacion": {"key_aspects": ["Excel course for warehouse staff"], "figures": {}}}
    assert conflicts(SPAIN, other, seleccion=DRAFTS["seleccion"], capacitacion=DRAFTS["capacitacion"]) == []


# --- in the graph ---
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
        return ticket, {s.department_id: s for s in sections}, service.get_trace(session, ticket_id)


def test_arbitration_sends_training_back_before_anybody_approves(engine, monkeypatch):
    ticket_id, model = drafted(engine, monkeypatch, 1,
                               write_capacitacion=[DRAFTS["capacitacion"], SEQUENCED_30])
    work(engine, ticket_id)
    ticket, sections, trace = read(engine, ticket_id)
    [resolved] = ticket.arbitrations
    assert resolved["conflict_id"] == "ttc-vs-training-window" and resolved["arbiter"] == "Marcos Ibáñez"
    assert resolved["next"] == ["request_changes:capacitacion"]
    assert sections["capacitacion"].revisions == 1 and sections["seleccion"].revisions == 0
    assert sections["capacitacion"].last_decision["conflict_id"] == "ttc-vs-training-window"
    assert {s.approval_status for s in sections.values()} == {"pending"}
    [event] = [e for e in trace if e.agent == "arbitration"]
    assert event.input["conflicts"] and event.output["arbitration"]


def test_approving_without_the_sla_is_blocked_until_it_is_explicit(engine, monkeypatch):
    no_sla = DRAFTS["soporte"].replace("24-hour response SLA", "quick answer")
    ticket_id, _ = drafted(engine, monkeypatch, 2, write_soporte=[no_sla] * 3 + [DRAFTS["soporte"]])
    work(engine, ticket_id)
    ticket, sections, _ = read(engine, ticket_id)
    assert ticket.arbitrations[0]["conflict_id"] == "support-sla-missing"
    assert "24-hour response SLA" in sections["soporte"].draft_content
    answer(engine, ticket_id, "soporte")
    work(engine, ticket_id, "soporte")
    assert read(engine, ticket_id)[0].status == "done"


def test_arbitration_reopens_a_section_that_was_already_approved(engine, monkeypatch):
    slower = DRAFTS["seleccion"].replace("30 business days", "40 business days")
    later = SEQUENCED_30.replace("earlier than 30", "earlier than 40")
    ticket_id, model = drafted(engine, monkeypatch, 1, write_seleccion=[DRAFTS["seleccion"], slower],
                               write_capacitacion=[DRAFTS["capacitacion"], SEQUENCED_30, later])
    work(engine, ticket_id)
    answer(engine, ticket_id, "capacitacion")
    work(engine, ticket_id, "capacitacion")
    answer(engine, ticket_id, "seleccion", "request_changes", "Say 40 business days")
    work(engine, ticket_id, "seleccion")
    ticket, sections, _ = read(engine, ticket_id)
    assert sections["capacitacion"].approval_status == "pending"  # Elena has to see the new text
    assert sections["capacitacion"].approver is None and "40 business days" in sections["capacitacion"].draft_content


def test_unresolved_conflict_is_rejected_at_the_limit(engine, monkeypatch):
    in_dollars = DRAFTS["seleccion"].replace("in EUR", "in USD")
    ticket_id, model = drafted(engine, monkeypatch, 1, write_seleccion=in_dollars)
    work(engine, ticket_id)
    ticket, sections, _ = read(engine, ticket_id)
    assert [a["next"] for a in ticket.arbitrations] == [
        *[["request_changes:seleccion"]] * MAX_REVISIONS, ["reject:seleccion"]]
    assert sections["seleccion"].approval_status == "rejected" and sections["seleccion"].revisions == MAX_REVISIONS
    assert ticket.status == "waiting_for_approval"  # training still waits for Elena
    answer(engine, ticket_id, "capacitacion")
    work(engine, ticket_id, "capacitacion")
    assert read(engine, ticket_id)[0].status == "needs_human_review"


def test_arbitration_has_no_access_to_a_model():
    import data.pipelines.rfp_produce.arbitration as module

    assert "llm" not in vars(module)
