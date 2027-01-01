"""The two graphs of Part 3.

One branch per department, each with its own checkpoint thread (rfp-<ticket>:<department>), so an
owner who hasn't answered only holds back that department:

    request_approval -> human_approval (interrupt) -> apply_decision --approve / final reject--> END
          ^                                                 |
          +---------- revise (Part 2 loop) <--changes-------+

And one coordinator per ticket (rfp-<ticket>), run each time a branch settles:

    check_conflicts --conflict--> arbitrate -> END        (the affected branches go on)
           |--every section approved--> synthesize -> END
           +--otherwise--> END                            (still waiting for owners)
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Callable, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from data.pipelines.rfp_intake.trace import traced
from data.pipelines.rfp_produce.approval import MAX_REVISIONS, InvalidDecision, validate


class BranchStore(Protocol):
    """What a branch does outside the graph. Every method can safely run twice."""
    def request(self) -> dict[str, Any]: ...
    def apply(self, decision: dict[str, Any], rewrite: bool) -> None: ...
    def revise(self, decision: dict[str, Any], revision: int) -> dict[str, Any]: ...


class BranchState(TypedDict, total=False):
    ticket_id: str
    revisions: int
    payload: dict[str, Any]  # what the owner is shown
    decision: dict[str, Any] | None
    section: dict[str, Any]
    trace: Annotated[list[dict[str, Any]], operator.add]


def build_branch(department: str, store: BranchStore, checkpointer):
    def start(state: BranchState) -> str:
        # An approved branch is run again only when the arbitration reopens it.
        return "apply_decision" if state.get("decision") else "request_approval"

    def request_approval(state: BranchState) -> dict:
        return {"payload": store.request(), "revisions": state.get("revisions", 0), "decision": None}

    def human_approval(state: BranchState) -> dict:
        payload = state["payload"]
        while True:
            answer = interrupt(payload)
            try:
                return {"decision": validate(answer, department, state["revisions"]).model_dump()}
            except InvalidDecision as exc:  # stays paused, and says why
                payload = state["payload"] | {"error": str(exc)}

    def rewrites(state: BranchState) -> bool:
        return state["decision"]["decision"] != "approve" and state.get("revisions", 0) < MAX_REVISIONS

    def apply_decision(state: BranchState) -> dict:
        store.apply(state["decision"], rewrites(state))
        return {}

    def after_decision(state: BranchState) -> str:
        return "revise" if rewrites(state) else END

    def revise(state: BranchState) -> dict:
        revision = state["revisions"] + 1
        return {"section": store.revise(state["decision"], revision), "revisions": revision}

    graph = StateGraph(BranchState)
    for name, node, agent, reads in (
            ("request_approval", request_approval, "approval_request", ("revisions",)),
            ("human_approval", human_approval, "department_owner", ("payload",)),
            ("apply_decision", apply_decision, "approval_recorder", ("decision",)),
            ("revise", revise, "section_reviser", ("decision", "revisions"))):
        graph.add_node(name, traced(agent, node, reads=reads, department=department))
    graph.add_conditional_edges(START, start, ["request_approval", "apply_decision"])
    graph.add_edge("request_approval", "human_approval")
    graph.add_edge("human_approval", "apply_decision")
    graph.add_conditional_edges("apply_decision", after_decision, ["revise", END])
    graph.add_edge("revise", "request_approval")
    return graph.compile(checkpointer=checkpointer)


class TicketState(TypedDict, total=False):
    ticket_id: str
    conflicts: list[dict[str, Any]]
    all_approved: bool
    arbitration: list[dict[str, Any]]
    document: dict[str, Any] | None
    trace: Annotated[list[dict[str, Any]], operator.add]


def build_coordinator(check: Callable[[], dict[str, Any]], resolve: Callable[[list[dict]], list[dict]],
                      publish: Callable[[], dict[str, Any] | None], checkpointer):
    def check_conflicts(state: TicketState) -> dict:
        return check()

    def next_step(state: TicketState) -> str:
        if state["conflicts"]:
            return "arbitrate"
        return "synthesize" if state["all_approved"] else END

    def arbitrate(state: TicketState) -> dict:
        return {"arbitration": resolve(state["conflicts"])}

    def synthesize(state: TicketState) -> dict:
        return {"document": publish()}

    graph = StateGraph(TicketState)
    graph.add_node("check_conflicts", traced("conflict_detector", check_conflicts, reads=("ticket_id",)))
    graph.add_node("arbitrate", traced("arbitration", arbitrate, reads=("conflicts",)))
    graph.add_node("synthesize", traced("document_synthesizer", synthesize, reads=("ticket_id", "all_approved")))
    graph.add_edge(START, "check_conflicts")
    graph.add_conditional_edges("check_conflicts", next_step, ["arbitrate", "synthesize", END])
    graph.add_edge("arbitrate", END)
    graph.add_edge("synthesize", END)
    return graph.compile(checkpointer=checkpointer)
