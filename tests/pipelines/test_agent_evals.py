"""Evals for the LangGraph sales agent, asserted against RECORDED traces of real runs.

Fixtures: tests/pipelines/fixtures/agent_traces/*.json, produced by
    uv run --project services/api python -m services.agent.record_eval_traces
(real Qdrant + 4Geeks models + the real incident manager). No live call happens here.

Run all pipeline tests (RAG + agent):  uv run pytest tests/pipelines -q
"""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "pipelines" / "fixtures" / "agent_traces"

from services.agent.harness.policy import REDIRECT_LINE  # noqa: E402

# Fixtures recorded before the guardrails (graph "agent-mcp-v1") have no input_guard /
# output_guard steps. Comparing the order WITHOUT those two nodes keeps every eval valid both for
# the old recordings and for re-recorded ones (graph "agent-guardrails-v1").
GUARD_NODES = {"input_guard", "output_guard",
               "memory_gate", "recall_memory", "propose_memory"}   # + Milestone 8 Part 1 memory nodes
GRAPH_VERSIONS = {"agent-mcp-v1", "agent-memory-v1", "agent-guardrails-v1"}
# What the pre-guardrail graph answered when nothing cleared min_score (sales wording).
LEGACY_NO_CONTEXT_ANSWER = ("I don't have information about that in Nexova's sales knowledge base. "
                            "Please check with a senior account manager before answering the prospect.")


def order(record: dict) -> list[str]:
    return [n for n in record["node_order"] if n not in GUARD_NODES]


def trace(name: str) -> dict:
    path = FIXTURES / f"{name}.json"
    if not path.exists():
        pytest.fail(f"Missing {path.name}: run `uv run --project services/api python -m services.agent.record_eval_traces`")
    return json.loads(path.read_text(encoding="utf-8"))


def step(record: dict, node: str) -> dict:
    return next(s for s in record["steps"] if s["node"] == node)


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


# ------------------------------------------------------------------ eval 1: node order
def test_eval_retrieve_runs_before_generation():
    record = trace("pricing_8_week_training")
    assert order(record) == ["receive_question", "route_intent", "retrieve", "generate"]
    assert record["error"] is None
    assert [s["order"] for s in record["steps"]] == [1, 2, 3, 4]


# --------------------------------------------- eval 2: grounded in the BRIEFING knowledge base
def test_eval_pricing_answer_is_grounded_in_the_knowledge_base():
    record = trace("pricing_8_week_training")
    chunks = step(record, "retrieve")["output"]["chunks"]
    assert any(c["source_document"] == "pricing-model" and "Corporate training" in c["section"]
               for c in chunks), "the pricing chunk for training programs must be retrieved"
    answer = record["answer"]
    assert "6,200" in answer or "6200" in answer               # nexova-pricing-model.en.md: 8-week = 6,200 USD
    assert "15" in answer                                       # ... for groups of up to 15 people
    # Faithfulness (BRIEFING section 4): every number in the answer comes from the retrieved
    # chunks or the question itself, never from the model's imagination.
    allowed = _numbers(" ".join(c["text"] for c in chunks) + " " + record["question"])
    invented = _numbers(answer) - allowed
    assert not invented, f"numbers not found in the retrieved context: {invented}"


def test_eval_discount_objection_defers_to_approval_and_keeps_22_percent():
    record = trace("objection_discount_15")
    assert order(record) == ["receive_question", "route_intent", "retrieve", "generate"]
    chunks = step(record, "retrieve")["output"]["chunks"]
    assert any(c["source_document"] == "objection-handling" for c in chunks)
    answer = record["answer"].lower()
    assert "22%" in answer
    assert "approv" in answer                                   # BRIEFING section 6: defer to a human
    assert not re.search(r"\b(we can|i can|happy to) (do|offer|give)[^.]*15%", answer)


# ------------------------------------------- eval 3: error path ends without retrieval
def test_eval_empty_question_ends_before_retrieval():
    record = trace("empty_question")
    assert order(record) == ["receive_question"]
    assert record["error"] == "empty_question"
    assert record["answer"] is None


# ----------------------------------- eval 4: no context -> honest answer, model not called
def test_eval_off_topic_question_gets_honest_answer_without_generation():
    record = trace("off_topic_weather")
    assert "generate" not in record["node_order"]
    if record["graph_version"] == "agent-mcp-v1":     # recorded before the guardrails
        assert order(record) == ["receive_question", "route_intent", "retrieve", "no_context"]
        assert step(record, "retrieve")["output"]["chunks"] == []
        assert record["answer"] == LEGACY_NO_CONTEXT_ANSWER
    else:                                             # guardrails: weather is small talk -> redirect
        assert record["route"] == "casual" and "retrieve" not in record["node_order"]
        assert record["answer"].endswith(REDIRECT_LINE)


# ------------------------------------------------ eval 5: every transition is checkpointed
@pytest.mark.parametrize("name", ["pricing_8_week_training", "off_topic_weather", "empty_question",
                                  "ticket_status_96", "ticket_missing_482"])
def test_eval_every_transition_is_checkpointed(name):
    record = trace(name)
    after = [c["after_node"] for c in record["checkpoints"] if c["after_node"]]
    assert after == record["node_order"]                        # one checkpoint after each node
    assert record["checkpoints"][-1]["next"] == []              # the run reached END


# ============================ Part 2: routing between the knowledge base and the ticket tool
STATUS_WORDS = re.compile(r"\b(Open|In progress|Resolved|Discarded)\b")


def test_eval_ticket_question_is_answered_by_the_tool_not_the_rag():
    record = trace("ticket_status_96")
    assert record["route"] == "ticket_tool"
    assert record["sources_used"] == ["ticket_tool"]            # RAG never ran
    assert "retrieve" not in record["node_order"]
    assert record["tool_outcome"] == "success"
    ticket = step(record, "lookup_ticket")["output"]["tickets"][0]
    assert ticket["ticket_id"] == 96
    # The answer states exactly the status the incident manager returned.
    from services.agent.tools import STATUS_LABELS
    assert f"is **{STATUS_LABELS[ticket['status']]}**" in record["answer"]
    assert set(STATUS_WORDS.findall(record["answer"])) == {STATUS_LABELS[ticket["status"]]}


def test_eval_policy_question_is_answered_by_the_rag_not_the_tool():
    record = trace("rag_shortlist_policy")
    assert record["route"] == "rag"
    assert record["sources_used"] == ["rag"]                    # ticket tool never ran
    assert "lookup_ticket" not in record["node_order"]
    chunks = step(record, "retrieve")["output"]["chunks"]
    assert any(c["source_document"] == "objection-handling" for c in chunks)
    answer = record["answer"].lower()
    assert "additional round" in answer and "feedback" in answer   # objection guide, grounded


def test_eval_missing_ticket_gets_honest_fallback_never_a_made_up_status():
    record = trace("ticket_missing_482")
    assert record["tool_outcome"] == "not_found"
    assert order(record) == ["receive_question", "route_intent", "lookup_ticket",
                                    "handle_tool_failure", "synthesize_answer"]
    assert "couldn't find ticket #482" in record["answer"]
    assert not STATUS_WORDS.search(record["answer"])


def test_eval_mixed_question_runs_tool_then_rag_in_that_order():
    record = trace("ticket_and_policy")
    assert record["route"] == "both"
    assert record["sources_used"] == ["ticket_tool", "rag"]
    order_ = order(record)
    assert order_.index("lookup_ticket") < order_.index("retrieve") < order_.index("synthesize_answer")
    retrieve = step(record, "retrieve")["output"]
    assert "96" not in retrieve["searched"]                    # knowledge base searched without the ticket part
    assert any(c["source_document"] == "objection-handling" for c in retrieve["chunks"])
    answer = record["answer"]
    assert "is **" in answer and "#96" in answer               # ticket part: live status from the tool
    assert "additional round" in answer.lower()                # policy part: objection-handling guide


@pytest.mark.parametrize("name, tool", [("ticket_status_96", "get_incident"),
                                        ("ticket_missing_482", "get_incident"),
                                        ("ticket_and_policy", "get_incident")])
def test_eval_ticket_lookups_went_through_the_mcp_server(name, tool):
    record = trace(name)
    assert record["graph_version"] in GRAPH_VERSIONS
    assert record["tool_via"] == f"mcp:company-tools/{tool}"
