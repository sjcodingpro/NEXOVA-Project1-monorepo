"""Graph state: the minimum each node needs to do its job and pick the next step.

Deliberately NOT included:
- conversation history: every question is answered on its own; no node reads earlier turns,
  so carrying them would only grow the state and the checkpoints;
- embeddings or similarity scores: retrieve() already applies the min_score threshold and
  returns plain payloads, and scores must never reach the client.

Part 2 adds only what routing and the ticket tool need: the router's decision (route,
rationale, the ticket id or status it extracted), the tool's typed result, and the honest
fallback text when the tool fails.

Milestone 8 Part 2 (guardrails) adds the session (which client account is being served), the
input guard's decision, the isolated <untrusted_source> blocks the model may read, and the
guardrail events each node produced (concatenated like trace_steps, logged by run_agent).

Milestone 8 Part 1 (memory) adds the session (who is talking, so every memory write has an
author), the approved memories recalled for this turn, the model's memory_proposal (a
suggestion, never written from state) and the classified decision on a pending proposal.
Pending proposals themselves live in the memory store, not in graph state: each run is a new
thread, and the proposal must survive until the user's NEXT message.
"""
from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

Route = Literal["rag", "ticket_tool", "both", "blocked", "casual", "memory_decision"]


class AgentState(TypedDict, total=False):
    question: str                    # normalised question
    route: Route | None              # set by route_intent
    route_rationale: str | None      # why route_intent chose it (shown in the trace)
    ticket_query: dict | None        # TicketLookupInput as a dict: {"ticket_id"} or {"status"}
    rag_question: str | None         # what retrieve() searches: the question minus its ticket part (route "both")
    tool_result: dict | None         # TicketLookupOutput as a dict
    tool_fallback: str | None        # honest text when the ticket tool failed
    context: list[dict] | None       # payloads from retrieve() (None until it runs)
    answer: str | None               # final answer
    error: str | None                # machine-readable failure code, e.g. "retrieval_failed"
    # Each node appends one entry; the reducer concatenates instead of overwriting, so the
    # final state holds the full ordered list of what ran and what it produced.
    trace_steps: Annotated[list[dict], operator.add]
    # ---- guardrails (Milestone 8 Part 2)
    session: dict                    # SupportSession.as_state(): session_id, client_id, client_name, user_id
    guard: dict | None               # input guard decision: verdict, guardrail, failure_type, reason, signals
    wrapped_sources: list[str] | None  # isolated <untrusted_source> blocks (user role only)
    guardrail_events: Annotated[list[dict], operator.add]
    # ---- memory (Milestone 8 Part 1)
    # (session.user_id: the internal support agent who authorises memory writes; None = no writes)
    memories: list[dict] | None      # approved MemoryEntry dicts recalled for this question
    memory_proposal: dict | None     # MemoryProposal from the structured model output (not yet offered)
    memory_decision: dict | None     # Decision on the pending proposal, if there was one
    memory_resolved: bool            # a pending proposal was closed this turn (no new one this turn)
    memory_note: str | None          # what happened to the pending proposal, shown with the answer
