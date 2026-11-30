"""Build, compile and run the Nexova support agent graph.

    receive_question ──(empty/too long)─────────────────────────────────► END
           ▼
      input_guard ──(block: security/content, fixed refusal; closes any pending memory proposal)──► END
           ▼ (allow / casual)
      memory_gate ──(message only answered a pending memory proposal)───► output_guard ─► END
           │            (classified approve / reject / edit / unclear; write or discard + audit)
           │ (casual) ─► casual_answer ─► output_guard ─► END
           ▼ (allow)
      recall_memory     (READ approved memories of this client account through the memory interface)
           ▼
      route_intent ──(rag)──────────────────────────┐
           │ (ticket_tool / both)                   ▼
      lookup_ticket ──(failed)──► handle_tool_failure   retrieve ──(error, rag)──► END
           │ (found)                  │                 │ rag: chunks / memories ─► generate
           │ ticket_tool ─────────────┴─► synthesize_answer ◄── both    │ rag: none ─► no_context
           │ both ───────────────────────────────► retrieve             │
    generate, no_context and synthesize_answer ─► propose_memory ─► output_guard ─► END
    (memory_proposal -> BRIEFING memory policy + guardrails -> ONE pending proposal, asked in the reply)

GRAPH is compiled at import time, so a structural error (an edge to a missing node, a node
with no path to END...) stops the API from starting instead of failing on a live request.
A MemorySaver checkpointer stores the state after every node (thread_id = trace_id), and
each run's trace records those checkpoints, the route taken and the sources used.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from services.agent import nodes
from services.agent.harness import observability
from services.agent.harness.policy import SupportSession, default_client_id
from services.agent.state import AgentState
from services.agent.tracing import save_trace

GRAPH_VERSION = "agent-guardrails-v1"
logger = logging.getLogger("nexova.agent")
SOURCES = {"lookup_ticket": "ticket_tool", "retrieve": "rag"}


def build_graph(checkpointer=None):
    builder = StateGraph(AgentState)
    builder.add_node("receive_question", nodes.receive_question)
    builder.add_node("input_guard", nodes.input_guard)
    builder.add_node("memory_gate", nodes.memory_gate)
    builder.add_node("casual_answer", nodes.casual_answer)
    builder.add_node("recall_memory", nodes.recall_memory)
    builder.add_node("route_intent", nodes.route_intent)
    builder.add_node("lookup_ticket", nodes.lookup_ticket_node)
    builder.add_node("handle_tool_failure", nodes.handle_tool_failure)
    builder.add_node("retrieve", nodes.retrieve_node)
    builder.add_node("generate", nodes.generate_node)
    builder.add_node("no_context", nodes.no_context_node)
    builder.add_node("synthesize_answer", nodes.synthesize_answer)
    builder.add_node("propose_memory", nodes.propose_memory)
    builder.add_node("output_guard", nodes.output_guard)

    builder.add_edge(START, "receive_question")
    builder.add_conditional_edges("receive_question", nodes.route_after_receive,
                                  {"input_guard": "input_guard", "end": END})
    builder.add_conditional_edges("input_guard", nodes.route_after_input_guard,
                                  {"memory_gate": "memory_gate", "end": END})
    builder.add_conditional_edges("memory_gate", nodes.route_after_memory_gate,
                                  {"output_guard": "output_guard", "casual_answer": "casual_answer",
                                   "recall_memory": "recall_memory"})
    builder.add_edge("casual_answer", "output_guard")
    builder.add_edge("recall_memory", "route_intent")
    builder.add_conditional_edges("route_intent", nodes.route_after_intent,
                                  {"retrieve": "retrieve", "lookup_ticket": "lookup_ticket"})
    builder.add_conditional_edges("lookup_ticket", nodes.route_after_lookup,
                                  {"handle_tool_failure": "handle_tool_failure", "retrieve": "retrieve",
                                   "synthesize_answer": "synthesize_answer"})
    builder.add_conditional_edges("handle_tool_failure", nodes.route_after_tool_failure,
                                  {"retrieve": "retrieve", "synthesize_answer": "synthesize_answer"})
    builder.add_conditional_edges("retrieve", nodes.route_after_retrieve,
                                  {"generate": "generate", "no_context": "no_context",
                                   "synthesize_answer": "synthesize_answer", "end": END})
    builder.add_edge("generate", "propose_memory")
    builder.add_edge("no_context", "propose_memory")
    builder.add_edge("synthesize_answer", "propose_memory")
    builder.add_edge("propose_memory", "output_guard")
    builder.add_edge("output_guard", END)
    return builder.compile(checkpointer=checkpointer)


# Compiled once, before anything is served.
CHECKPOINTER = MemorySaver()
GRAPH = build_graph(CHECKPOINTER)


def _checkpoints(graph, config) -> list[dict]:
    """Every saved checkpoint for this run, oldest first: which step, which node wrote it,
    and which node runs next. Proves (and lets you inspect) each state transition."""
    history = list(graph.get_state_history(config))
    out = []
    for snap in reversed(history):
        meta = snap.metadata or {}
        steps_so_far = snap.values.get("trace_steps") or []
        out.append({
            "step": meta.get("step"),
            "after_node": steps_so_far[-1]["node"] if steps_so_far else None,
            "next": list(snap.next),
            "state_keys": sorted(snap.values.keys()),
            "checkpoint_id": snap.config["configurable"].get("checkpoint_id"),
        })
    return out


def run_agent(question: str, *, session: SupportSession | None = None, session_id: str | None = None,
              user_id: str | None = None, graph=None, persist: bool = True) -> dict:
    """Run the graph for one message of a conversation and return (and persist) its trace.

    session: which client account is served (guardrails) and, optionally, which internal support
    agent is talking (memory). Callers may pass a SupportSession, or just session_id / user_id
    for the default client account. A memory proposal made in one turn is answered in the next
    turn of the same session_id; without a user_id the agent never offers to remember anything."""
    graph = graph or GRAPH
    if session is None:
        session = SupportSession(client_id=default_client_id(),
                                 session_id=session_id or f"sess-{uuid.uuid4().hex[:10]}",
                                 user_id=user_id or os.environ.get("AGENT_DEFAULT_USER_ID") or None)
    trace_id = f"run-{uuid.uuid4().hex[:12]}"
    config = {"configurable": {"thread_id": trace_id}}
    started = datetime.now(timezone.utc)
    try:
        final = graph.invoke({"question": question, "trace_steps": [], "guardrail_events": [],
                              "session": session.as_state()}, config)
    except Exception as exc:  # anything a node didn't handle itself
        final = {"question": question, "error": "agent_failed", "answer": None,
                 "trace_steps": [{"node": "graph", "summary": f"failed: {type(exc).__name__}",
                                  "output": {"error": "agent_failed"}, "duration_ms": None}]}
    steps = [{"order": i + 1, **s} for i, s in enumerate(final.get("trace_steps", []))]
    guardrails = observability.record_events(final.get("guardrail_events") or [], session_id=session.session_id,
                                             trace_id=trace_id, client_id=session.client_id, persist=persist)
    record = {
        "trace_id": trace_id,
        "graph_version": GRAPH_VERSION,
        "started_at": started.isoformat(timespec="seconds"),
        "question": question,
        "session_id": session.session_id,
        "client_id": session.client_id,
        "user_id": session.user_id,
        "route": final.get("route"),
        "route_rationale": final.get("route_rationale"),
        # Which data sources ran, in order: "ticket_tool" (incident manager) and/or "rag".
        "sources_used": [SOURCES[s["node"]] for s in steps if s["node"] in SOURCES],
        "tool_outcome": (final.get("tool_result") or {}).get("outcome"),
        # Transport evidence: which MCP server tool answered (None when no ticket lookup ran).
        "tool_via": (final.get("tool_result") or {}).get("via"),
        "node_order": [s["node"] for s in steps],
        "steps": steps,
        "answer": final.get("answer"),
        "error": final.get("error"),
        "guard": final.get("guard"),
        # Every block / redirect / sanitisation in this run, with its failure type.
        "guardrails": guardrails,
        # Memory evidence: what was recalled, proposed and decided in this turn.
        "memory": {
            "recalled": [m["memory_id"] for m in final.get("memories") or []],
            "proposal": final.get("memory_proposal"),
            "decision": final.get("memory_decision"),
        },
        "checkpoints": _checkpoints(graph, config) if getattr(graph, "checkpointer", None) else [],
    }
    if persist:
        try:
            save_trace(record)
        except OSError:  # a full or read-only disk must not cost the support agent their answer
            logger.exception("could not persist trace %s", trace_id)
    return record
