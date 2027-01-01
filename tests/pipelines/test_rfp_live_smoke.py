"""Parts 1 and 2 with the real model. Opt-in, needs a valid RAG_API_KEY in .env:

    RFP_LIVE_SMOKE=1 uv run pytest tests/pipelines/test_rfp_live_smoke.py -v
"""
import os

import pytest
from dotenv import load_dotenv
from rfp_fakes import DRAFTS, sample, section_input

from data.pipelines.rfp_intake.graph import GRAPH
from data.pipelines.rfp_intake.service import REPO_ROOT

pytestmark = pytest.mark.skipif(os.environ.get("RFP_LIVE_SMOKE") != "1", reason="set RFP_LIVE_SMOKE=1")


def run(number: int, tmp_path) -> dict:
    load_dotenv(REPO_ROOT / ".env")
    return GRAPH.invoke({"pdf_path": str(sample(number)), "markdown_path": str(tmp_path / "d.md"), "analyses": []})


def test_vantex_is_accepted(tmp_path):
    state = run(1, tmp_path)
    assert state["classifier"]["is_rfp"]
    assert {w["department"] for w in state["workstreams"]} == {"seleccion", "capacitacion"}
    meta = state["metadata"]
    assert "Vantex" in meta["client_name"] and meta["client_hq"] == "Spain" and meta["currency"] == "EUR"
    assert meta["deadline_date"] == "2026-08-18" and meta["budget_range"] is None
    figures = {a["department"]: a["figures"] for a in state["analyses"]}
    assert "5" in figures["seleccion"]["roles"] and "40" in figures["capacitacion"]["participants"]


def test_nubesoft_is_accepted(tmp_path):
    state = run(2, tmp_path)
    departments = {w["department"] for w in state["workstreams"]}
    assert state["classifier"]["is_rfp"] and {"soporte"} <= departments <= {"soporte", "seleccion"}
    assert state["metadata"]["client_hq"] == "Miami" and state["metadata"]["currency"] == "USD"
    support = next(a for a in state["analyses"] if a["department"] == "soporte")
    assert "12" in support["figures"]["agents"] and support["figures"]["volume"] is None


def test_vendor_pitch_is_discarded(tmp_path):
    state = run(3, tmp_path)
    assert not state["classifier"]["is_rfp"] and "workstreams" not in state


@pytest.mark.parametrize("department, currency", [("seleccion", "EUR"), ("capacitacion", "EUR"), ("soporte", "USD")])
def test_part_2_writes_a_section_that_passes(department, currency):
    from data.pipelines.rfp_response.graph import MAX_ITERATIONS, build_graph

    load_dotenv(REPO_ROOT / ".env")
    metadata, workstream = section_input(department)
    state = build_graph(lambda *a: None, lambda section: None).invoke(
        {"metadata": metadata, "workstreams": [workstream], "other_clients": [], "sections": []})
    [section] = state["sections"]
    evaluation = section["evaluation"]
    assert evaluation["overall_pass"], evaluation["feedback_for_generator"]
    assert evaluation["iterations"] <= MAX_ITERATIONS and currency in section["draft"]


def test_part_2_notices_what_a_section_leaves_out():
    from data.pipelines.rfp_response.evaluators import relevance

    load_dotenv(REPO_ROOT / ".env")
    draft = DRAFTS["soporte"].replace(" before the start on August 23rd", "").replace("12 agents", "agents")
    result = relevance.evaluate("soporte", draft, section_input("soporte")[1])
    assert not result.passed and "August 23rd" in " ".join(result.missing_aspects)
