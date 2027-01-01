"""Department workers, and the checks that keep invented figures out."""
import pytest
from rfp_fakes import NUBESOFT, VANTEX, install, markdown

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.agents.metadata import extract_metadata
from data.pipelines.rfp_intake.agents.workers import WORKERS
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_intake.grounding import unsupported_numbers

META = {"client_name": "NubeSoft", "client_hq": "Miami", "currency": "USD", "deadline": "August 23rd",
        "scope": "SCOPE-OF-ALL-DEPARTMENTS"}
EXTRACT = "We think we need something like 12 support agents covering us 24/7."


def test_there_is_one_worker_per_briefing_department():
    assert set(WORKERS) == set(DEPARTMENTS)


def test_support_worker_reports_stated_figures_and_asks_for_missing_ones(monkeypatch):
    model = install(monkeypatch, NUBESOFT)
    out = WORKERS["soporte"](META, EXTRACT)
    assert out.key_aspects == ["12 support agents covering 24/7"]
    assert out.figures["agents"] == "12" and out.figures["response_sla"] is None
    assert "What response time does the client expect from the support team?" in out.open_questions
    assert "How many tickets or contacts per month should the team expect?" in out.open_questions
    assert out.suggested_contact_role == "Customer Support (outsourcing) — Roberto Díaz"
    assert EXTRACT in model.prompt_for("soporte")
    assert "SCOPE-OF-ALL-DEPARTMENTS" not in model.prompt_for("soporte")


@pytest.mark.parametrize("invented", ["Team of 15 agents", "Team of fifteen agents"])
def test_invented_figures_are_removed(monkeypatch, invented):
    install(monkeypatch, {"soporte": {
        "key_aspects": ["12 agents", invented], "figures": {"agents": "12", "volume": "800 tickets a month"},
        "open_questions": ["Is the usual 90-day guarantee enough?"]}})
    out = WORKERS["soporte"](META, EXTRACT)
    text = out.model_dump_json()
    assert out.key_aspects == ["12 agents"] and out.figures["volume"] is None
    assert not any(bad in text for bad in ("15", "fifteen", "800", "90-day"))
    assert "How many tickets or contacts per month should the team expect?" in out.open_questions
    assert any("not in the RFP" in q for q in out.open_questions)


def test_a_missing_figure_is_asked_once(monkeypatch):
    install(monkeypatch, {"soporte": {
        "key_aspects": ["12 agents"], "figures": {"agents": "12"}, "open_questions": [
            {"about": "volume", "question": "What is the expected contact volume?"},
            {"about": "agents", "question": "Do the agents include supervisors?"},
            {"about": "other", "question": "Which languages are needed?"}]}})
    questions = WORKERS["soporte"](META, EXTRACT).open_questions
    assert "What is the expected contact volume?" not in questions
    assert "How many tickets or contacts per month should the team expect?" in questions
    assert questions[-2:] == ["Do the agents include supervisors?", "Which languages are needed?"]


def test_worker_with_nothing_supported_fails_instead_of_returning_an_empty_section(monkeypatch):
    install(monkeypatch, {"soporte": {"key_aspects": ["99 agents"], "figures": {}, "open_questions": []}})
    with pytest.raises(llm.ModelReplyError):
        WORKERS["soporte"](META, EXTRACT)


@pytest.mark.parametrize("text,source,missing", [
    ("5 roles", "cinco posiciones", set()), ("five roles", "5 posiciones", set()),
    ("1,200 seats", "1.200 plazas", set()), ("due 2026-08-18", "August 18, 2026, 8 ago", set()),
    ("6 roles", "5 roles in 16 cities", {"6"}), ("2.5 hours", "25 hours", {"2.5"}),
    ("Once signed, start", "start", set()),
])
def test_number_matching(text, source, missing):
    assert unsupported_numbers(text, source) == missing


def test_metadata_of_the_formal_rfp(monkeypatch):
    install(monkeypatch, VANTEX)
    meta = extract_metadata(markdown(1))
    assert (meta["client_hq"], meta["currency"]) == ("Spain", "EUR")
    assert meta["deadline_date"] == "2026-08-18" and meta["client_contact"] == "Ricardo Núñez"


def test_metadata_never_invents_the_year_of_a_deadline(monkeypatch):
    install(monkeypatch, NUBESOFT)
    meta = extract_metadata(markdown(2))
    assert meta["currency"] == "USD" and meta["deadline"] == "August 23rd"
    assert meta["deadline_date"] is None and meta["deadline_type"] == "service_start"


def test_metadata_drops_unsupported_values(monkeypatch):
    install(monkeypatch, {"metadata": {"client_name": "Acme Corp", "client_hq": None, "budget_range": "50,000 EUR",
                                       "client_contact": "N/A", "deadline": "March 3"}})
    meta = extract_metadata(markdown(2))
    for key in ("client_name", "client_hq", "currency", "budget_range", "client_contact", "deadline"):
        assert meta[key] is None, key
