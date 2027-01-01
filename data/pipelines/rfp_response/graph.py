"""The RFP response graph: every department runs its own generator-evaluator loop, in parallel.

    assign ==> <department>: generate -> readability | relevance | compliance -> decide --pass or limit--> END
                                ^                                                  |
                                +------------- feedback_for_generator ------------+
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from data.pipelines.rfp_intake.metrics import ensure_tokenizer
from data.pipelines.rfp_intake.trace import traced
from data.pipelines.rfp_response import knowledge
from data.pipelines.rfp_response.evaluators import guidelines, readability, relevance
from data.pipelines.rfp_response.evaluators.guidelines import FIX_BY_RULE
from data.pipelines.rfp_response.generators import GENERATORS
from data.pipelines.rfp_response.schemas import (ComplianceResult, EvaluationResult, ReadabilityResult,
                                                 RelevanceResult)

# A draft is evaluated at most this many times. BRIEFING section 3 aims for fewer than 2 on average.
MAX_ITERATIONS = 3

# progress(department, stage): called as each stage starts, so the ticket shows what is happening.
Progress = Callable[[str, str], None]


class SectionState(TypedDict, total=False):
    metadata: dict[str, Any]
    workstream: dict[str, Any]
    other_clients: list[str]
    facts: list[str]
    instructions: str  # only when a finished section is rewritten (Part 3)
    draft: str
    iterations: int
    # One key per evaluator: they run at the same time and can't overwrite each other.
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    evaluation: EvaluationResult
    sections: Annotated[list[dict[str, Any]], operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]


class ResponseState(TypedDict, total=False):
    metadata: dict[str, Any]
    workstreams: list[dict[str, Any]]  # from the Part 1 handoff
    other_clients: list[str]
    sections: Annotated[list[dict[str, Any]], operator.add]
    trace: Annotated[list[dict[str, Any]], operator.add]


def build_feedback(read: ReadabilityResult, rel: RelevanceResult, comp: ComplianceResult) -> str:
    """Every problem with what to do about it, so the next draft can fix it."""
    lines = [f"[{rule}] {violation} {FIX_BY_RULE[rule]}" for rule, violation in zip(comp.rule_ids, comp.violations)]
    lines += [f"[RELEVANCE] Not answered: {m}. Address it, or say it is to be confirmed." for m in rel.missing_aspects]
    lines += [f"[READABILITY] {fix}" for fix in read.fixes]
    return "\n".join(f"- {line}" for line in lines)


def _section_graph(department: str, progress: Progress):
    def generate(state: SectionState) -> dict:
        progress(department, "drafting")
        facts = state["facts"] if "facts" in state else knowledge.company_facts(department)
        last = state.get("evaluation")
        text = GENERATORS[department](state["metadata"], state["workstream"], facts, previous=state.get("draft"),
                                      feedback=last.feedback_for_generator if last else state.get("instructions"))
        progress(department, "under_evaluation")
        return {"facts": facts, "draft": text, "iterations": state.get("iterations", 0) + 1}

    def check_readability(state: SectionState) -> dict:
        return {"readability": readability.evaluate(state["draft"])}

    def check_relevance(state: SectionState) -> dict:
        return {"relevance": relevance.evaluate(department, state["draft"], state["workstream"])}

    def check_compliance(state: SectionState) -> dict:
        context = guidelines.Context(department, state["metadata"], state["workstream"], state["facts"],
                                     state["other_clients"])
        return {"compliance": guidelines.evaluate(state["draft"], context)}

    def decide(state: SectionState) -> dict:
        results = (state["readability"], state["relevance"], state["compliance"])
        evaluation = EvaluationResult(
            department_id=department, readability=results[0], relevance=results[1], compliance=results[2],
            overall_pass=all(r.passed for r in results), feedback_for_generator=build_feedback(*results),
            iterations=state["iterations"])
        return {"evaluation": evaluation}

    def next_step(state: SectionState) -> str:
        done = state["evaluation"].overall_pass or state["iterations"] >= MAX_ITERATIONS
        return "finish" if done else "generate"

    def finish(state: SectionState) -> dict:
        return {"sections": [{"department": department, "draft": state["draft"],
                              "evaluation": state["evaluation"].stored()}]}

    graph = StateGraph(SectionState)
    for name, node, agent, reads in (
            ("generate", generate, "generator", ("workstream", "instructions", "evaluation")),
            ("check_readability", check_readability, "readability_evaluator", ("draft",)),
            ("check_relevance", check_relevance, "relevance_evaluator", ("draft",)),
            ("check_compliance", check_compliance, "compliance_evaluator", ("draft",)),
            ("decide", decide, "evaluation_merger", ("readability", "relevance", "compliance", "iterations"))):
        graph.add_node(name, traced(agent, node, reads=reads, department=department))
    graph.add_node("finish", finish)
    checks = ["check_readability", "check_relevance", "check_compliance"]
    graph.add_edge(START, "generate")
    for check in checks:
        graph.add_edge("generate", check)
    graph.add_edge(checks, "decide")  # waits for the three
    graph.add_conditional_edges("decide", next_step, ["generate", "finish"])
    graph.add_edge("finish", END)
    return graph.compile()


def rewrite_section(department: str, metadata: dict[str, Any], workstream: dict[str, Any], other_clients: list[str],
                    progress: Progress, instructions: str, previous: str | None) -> dict[str, Any]:
    """The same loop for a section that Part 3 sent back. Without `previous` it is written from scratch."""
    ensure_tokenizer()
    state = SectionState(metadata=metadata, workstream=workstream, other_clients=other_clients,
                         instructions=instructions)
    if previous:
        state["draft"] = previous
    return _section_graph(department, progress).invoke(state)["sections"][0]


def build_graph(progress: Progress, save: Callable[[dict[str, Any]], None]):
    """`save` receives each section as soon as its loop ends, without waiting for the others."""
    def section_node(department: str):
        loop = _section_graph(department, progress)

        def run(state: SectionState) -> dict:
            result = loop.invoke(state)
            section = result["sections"][0]
            save(section)
            return {"sections": [section], "trace": result["trace"]}
        return run

    def assign(state: ResponseState) -> dict:
        ensure_tokenizer()  # may download it: once, before the departments start
        return {}

    def fan_out(state: ResponseState) -> list[Send]:
        return [Send(w["department"], SectionState(metadata=state["metadata"], workstream=w,
                                                   other_clients=state["other_clients"]))
                for w in state["workstreams"]]

    graph = StateGraph(ResponseState)
    graph.add_node("assign", assign)
    graph.add_edge(START, "assign")
    for department in GENERATORS:
        graph.add_node(department, section_node(department))
        graph.add_edge(department, END)
    graph.add_conditional_edges("assign", fan_out, list(GENERATORS))
    return graph.compile()
