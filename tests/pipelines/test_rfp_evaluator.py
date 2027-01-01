"""The three evaluators: readability, relevance and the BRIEFING's rules (scripted model)."""
import pytest
from rfp_fakes import DRAFTS, FACTS, RESPONSE, install, section_input, verdicts

from data.pipelines.rfp_response.evaluators import guidelines, readability, relevance

GUARANTEE = "- Nexova's standard 90-day satisfaction guarantee is included.\n"


def comply(monkeypatch, department, draft, other_clients=(), **replies):
    install(monkeypatch, {**RESPONSE, **replies})
    metadata, workstream = section_input(department)
    return guidelines.evaluate(draft, guidelines.Context(department, metadata, workstream, FACTS[department],
                                                         list(other_clients)))


@pytest.mark.parametrize("department", ["seleccion", "capacitacion", "soporte"])
def test_good_section_passes_the_three_evaluators(monkeypatch, department):
    draft = DRAFTS[department]
    assert readability.evaluate(draft).passed
    compliance = comply(monkeypatch, department, draft)
    assert compliance.passed, compliance.violations
    assert relevance.evaluate(department, draft, section_input(department)[1]).passed


def test_non_breaking_hyphens_and_spaces_do_not_break_the_rules(monkeypatch):
    draft = DRAFTS["soporte"].replace("90-day", "90\u2011day").replace("24-hour", "24\u2011hour").replace(
        "2,400 USD", "2,400\u00a0USD")
    assert comply(monkeypatch, "soporte", draft).passed


# --- compliance: one broken BRIEFING rule at a time ---
@pytest.mark.parametrize("department, old, new, rule", [
    ("seleccion", GUARANTEE, "- We stand behind our work.\n", "NEXOVA_90_DAY_GUARANTEE"),
    ("soporte", GUARANTEE, "- The 90-day satisfaction guarantee is excluded.\n", "NEXOVA_90_DAY_GUARANTEE"),
    ("seleccion", "in EUR", "in USD", "NEXOVA_CURRENCY_BY_HQ"),
    ("soporte", "2,400 USD", "€2,400", "NEXOVA_CURRENCY_BY_HQ"),
    ("seleccion", "time-to-close: 30 business days", "time-to-close: 10 business days", "NEXOVA_MIN_TIME_TO_CLOSE"),
    ("seleccion", "time-to-close: 30 business days", "time-to-close: 2 weeks", "NEXOVA_MIN_TIME_TO_CLOSE"),
    ("soporte", "24-hour response SLA", "fast response", "NEXOVA_SUPPORT_24H_SLA"),
    ("soporte", "minimum contract is 6 months", "minimum contract is 9 months", "NEXOVA_NO_INVENTED_FIGURES"),
])
def test_breaking_a_briefing_rule_fails_compliance(monkeypatch, department, old, new, rule):
    assert old in DRAFTS[department]
    result = comply(monkeypatch, department, DRAFTS[department].replace(old, new))
    assert result.passed is False
    assert rule in result.rule_ids and len(result.violations) == len(result.rule_ids)
    assert rule in guidelines.FIX_BY_RULE


def test_naming_another_client_fails_compliance(monkeypatch):
    draft = DRAFTS["seleccion"] + "- We did the same for Acme Foods.\n"
    spotted = comply(monkeypatch, "seleccion", draft, client_names={"client_references": ["Acme Foods"]})
    known = comply(monkeypatch, "seleccion", draft, other_clients=["Acme Foods, S.L."])
    assert spotted.rule_ids == known.rule_ids == ["NEXOVA_ANONYMOUS_REFERENCES"]


def test_the_addressee_is_not_a_reference(monkeypatch):
    draft = DRAFTS["seleccion"] + "- This section is for Vantex Retail Group.\n"
    result = comply(monkeypatch, "seleccion", draft, other_clients=["Vantex Retail Group"],
                    client_names={"client_references": ["Vantex Retail Group"]})
    assert result.passed, result.violations


def test_unknown_headquarters_is_not_a_guessed_currency(monkeypatch):
    install(monkeypatch, RESPONSE)
    metadata, workstream = section_input("soporte")
    context = guidelines.Context("soporte", {**metadata, "client_hq": None}, workstream, FACTS["soporte"], [])
    assert guidelines.evaluate(DRAFTS["soporte"], context).rule_ids == ["NEXOVA_CURRENCY_BY_HQ"]


def test_support_rules_do_not_apply_to_training(monkeypatch):
    assert "24-hour" not in DRAFTS["capacitacion"]
    assert comply(monkeypatch, "capacitacion", DRAFTS["capacitacion"]).passed


# --- relevance and readability ---
def test_relevance_names_what_is_missing(monkeypatch):
    install(monkeypatch, {"relevance": lambda user: verdicts(user, {"P1": "no staffing"})})
    draft = DRAFTS["soporte"].replace("### Response SLA", "### Other")
    result = relevance.evaluate("soporte", draft, section_input("soporte")[1])
    assert result.passed is False
    assert result.missing_aspects == ['The heading "Response SLA" is missing',
                                      "12 support agents covering 24/7 (no staffing)"]


def test_a_point_without_a_verdict_is_asked_again(monkeypatch):
    partial = {"points": [{"id": "P1", "why": "stated", "answered": True}]}
    model = install(monkeypatch, {"relevance": [partial, verdicts]})
    assert relevance.evaluate("soporte", DRAFTS["soporte"], section_input("soporte")[1]).passed
    assert "no verdict for" in model.prompts_for("relevance")[1]


def test_long_sentences_fail_readability_and_are_quoted():
    sentence = ("Notwithstanding organizational considerations, the implementation of comprehensive leadership "
                "methodologies necessitates interdepartmental coordination, continuous administrative evaluation and "
                "the systematic documentation of transformational opportunities across every regional subsidiary.")
    result = readability.evaluate("\n\n".join([sentence] * 5))
    assert result.passed is False and result.score > readability.MAX_GRADE
    assert any(fix.startswith("Split this sentence") for fix in result.fixes)


def test_too_short_to_measure_fails_instead_of_crashing():
    result = readability.evaluate("## Title\n\nTo be confirmed.")
    assert result.passed is False and result.score is None and result.fixes
