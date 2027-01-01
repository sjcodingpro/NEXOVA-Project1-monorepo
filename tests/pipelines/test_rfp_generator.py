"""The department generators: what they receive and what they return (scripted model)."""
import pytest
from rfp_fakes import DRAFTS, FACTS, RESPONSE, install, section_input

from data.pipelines.rfp_response import knowledge
from data.pipelines.rfp_response.generators import FORMATS, GENERATORS


@pytest.mark.parametrize("department", ["seleccion", "capacitacion", "soporte"])
def test_generator_writes_its_own_section(monkeypatch, department):
    model = install(monkeypatch, RESPONSE)
    metadata, workstream = section_input(department)
    text = GENERATORS[department](metadata, workstream, FACTS[department])
    assert text.strip() == DRAFTS[department].strip()
    assert all(f"### {heading}" in text for heading in FORMATS[department].headings)
    assert model.agents_called() == [f"write_{department}"]
    prompt = model.prompt_for(f"write_{department}")
    assert workstream["key_aspects"][0] in prompt and FACTS[department][0] in prompt
    assert metadata["currency"] in prompt


def test_rewrite_gets_the_previous_draft_and_the_feedback(monkeypatch):
    model = install(monkeypatch, RESPONSE)
    metadata, workstream = section_input("soporte")
    GENERATORS["soporte"](metadata, workstream, [], previous="OLD DRAFT", feedback="- State the 24-hour SLA")
    prompt = model.prompt_for("write_soporte")
    assert "OLD DRAFT" in prompt and "- State the 24-hour SLA" in prompt


def test_without_the_knowledge_base_prices_stay_to_be_confirmed(monkeypatch):
    from data.pipelines import rag

    def down(*args, **kwargs):
        raise ConnectionError("qdrant is down")

    monkeypatch.setattr(rag, "retrieve", down)
    assert knowledge.company_facts("soporte") == []
    model = install(monkeypatch, RESPONSE)
    GENERATORS["soporte"](*section_input("soporte"), [])
    assert "leave every price to be confirmed" in model.prompt_for("write_soporte")


def test_internal_sales_advice_never_reaches_a_generator(monkeypatch):
    from data.pipelines import rag

    hits = [{"text": "Fee: 22%", "source_document": "pricing-model"},
            {"text": "If they push back, say...", "source_document": "objection-handling"}]
    monkeypatch.setattr(rag, "retrieve", lambda query, k: hits)
    assert knowledge.company_facts("seleccion") == ["Fee: 22%"]
