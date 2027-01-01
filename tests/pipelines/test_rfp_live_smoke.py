"""The BRIEFING's three sample PDFs with the real model. Opt-in, needs a valid RAG_API_KEY in .env:

    RFP_LIVE_SMOKE=1 uv run pytest tests/pipelines/test_rfp_live_smoke.py -v
"""
import os

import pytest
from dotenv import load_dotenv
from rfp_fakes import sample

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
