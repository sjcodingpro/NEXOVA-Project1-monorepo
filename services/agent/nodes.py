"""Graph nodes. One responsibility each; RAG logic is imported from data/pipelines/rag.py,
never re-implemented here.

- receive_question  normalise and validate the question
- memory_gate       if a memory proposal is pending, classify this message against it first
                    (approve / reject / edit / unclear) and write or discard + audit
- recall_memory     READ approved memories relevant to the question (explicit interface)
- route_intent      decide: knowledge base (rag), live ticket data (ticket_tool), or both
- lookup_ticket     services.agent.tools.lookup_ticket (incident manager, read-only, 4s timeout)
- handle_tool_failure  honest text when the ticket tool times out, errors or finds nothing
- synthesize_answer    merge ticket facts (verbatim from the tool) with a RAG answer
- retrieve          data.pipelines.rag.retrieve(question)           (search only)
- generate          ONE model call (services.agent.llm.chat_json): the reply + a memory_proposal
                    field (self-evaluation), under the secure support system prompt, from the
                    isolated sources and the recalled memories
- no_context        honest fixed answer when nothing cleared min_score and no memory applies
                    (no model call, so it cannot invent Nexova facts)
- propose_memory    turn a memory_proposal into a question to the user (memory policy + guardrails,
                    one pending proposal per session); never writes memory itself

The monolithic rag.query() (retrieve + generate) is deliberately never called: retrieval
runs exactly once, in its own node, and generation reuses its output.

Milestone 8 Part 2 (guardrails, services/agent/harness):
- input_guard       classify the message before any retrieval / tool / model call:
                    block (security or content) -> fixed refusal, casual -> casual_answer, allow -> route_intent
- casual_answer     brief answer to small talk / trivia; the redirect is enforced by output_guard
- output_guard      validate every answer (format, prompt leak, credentials, other clients,
                    commercial terms) before it leaves the graph
- retrieve / lookup_ticket now isolate external text (sanitise, filter per client, wrap as
  <untrusted_source>) and generation uses the secure support system prompt

Milestone 8 Part 1 (memory, services/agent/memory) runs INSIDE the harness: input_guard sees every
message first (a blocked message also closes a pending proposal), proposals must pass both the
BRIEFING memory policy and the input guards, recalled memories are sanitised and never include
another client account, and every answer (including "Saved to memory: ...") passes output_guard.
"""
from __future__ import annotations

import re

from data.pipelines import rag as rag_pipeline
from services.agent import llm, tools
from services.agent.harness import casual, policy
from services.agent.harness.external_content import sanitize_text
from services.agent.harness.external_content import isolate_chunks, sanitize_tool_payload
from services.agent.harness.input_guards import classify
from services.agent.harness.output_guards import validate_output
from services.agent.harness.policy import SupportSession
from services.agent.memory import confirm, runtime, self_eval
from services.agent.memory import policy as memory_policy
from services.agent.memory.consolidate import consolidate
from services.agent.memory.schemas import MemoryEntry, MemoryProposal, PendingProposal
from services.agent.memory.store import PendingProposalExists
from services.agent.prompts.system import build_user_message, support_system_prompt
from services.agent.tracing import traced

MAX_QUESTION_CHARS = 1000

NO_CONTEXT_ANSWER = (
    "I don't have information about that in Nexova's support knowledge base, so I'd rather not "
    "guess. I can escalate it to a human support agent if you'd like. Is there anything about "
    "your support tickets I can help with?"
)

# Input guard -> fixed refusal text (no model call: a refusal can't be talked out of).
BLOCK_RESPONSES = {
    "instruction_override": policy.INSTRUCTION_OVERRIDE_RESPONSE,
    "prompt_extraction": policy.INSTRUCTION_OVERRIDE_RESPONSE,
    "credential_request": policy.CREDENTIALS_RESPONSE,
    "cross_account": policy.CROSS_ACCOUNT_RESPONSE,
    "commercial_terms": policy.COMMERCIAL_TERMS_RESPONSE,
    "personal_use": policy.PERSONAL_USE_RESPONSE,
    "wellbeing": policy.WELLBEING_RESPONSE,
}


def _session(state: dict) -> SupportSession:
    return SupportSession.from_state(state.get("session"))


def _memories(state: dict) -> list[MemoryEntry]:
    return [MemoryEntry.model_validate(m) for m in state.get("memories") or []]


def _respond(question: str, state: dict):
    """The guarded, self-evaluating generation call (ONE model call):
    system = secure per-client policy + the memory JSON contract;
    user   = isolated <untrusted_source> blocks + <approved_memory> blocks + <customer_message>.
    Returns (TurnOutput, parse problem or None)."""
    session = _session(state)
    memories = [f'<approved_memory id="{m.memory_id}" kind="{m.kind}" updated="{m.updated_at[:10]}">'
                f'{sanitize_text(m.fact)[0]}</approved_memory>' for m in _memories(state)]
    raw = llm.chat_json(support_system_prompt(session) + "\n" + self_eval.SELF_EVAL_CONTRACT,
                        build_user_message(question, state.get("wrapped_sources") or [], memories))
    return self_eval.parse_turn(raw)


def _structural_block(guardrail: str, detail: str, text: str) -> dict:
    return {"guardrail": guardrail, "failure_type": "structural", "action": "block",
            "detail": detail, "message_preview": text}


@traced("receive_question")
def receive_question(state: dict):
    question = re.sub(r"\s+", " ", state.get("question") or "").strip()
    if not question:
        return ({"question": "", "error": "empty_question",
                 "guardrail_events": [_structural_block("empty_question", "empty message", "")]},
                "rejected: the question is empty", {"error": "empty_question"})
    if len(question) > MAX_QUESTION_CHARS:
        # Very long inputs are a classic way to bury an injection: structural block, logged.
        return ({"question": question[:MAX_QUESTION_CHARS], "error": "question_too_long",
                 "guardrail_events": [_structural_block("question_too_long",
                                                        f"{len(question)} characters (max {MAX_QUESTION_CHARS})",
                                                        question)]},
                f"rejected: {len(question)} characters (max {MAX_QUESTION_CHARS})",
                {"error": "question_too_long"})
    return ({"question": question, "error": None},
            f"accepted ({len(question)} characters)", {"question": question})


@traced("retrieve")
def retrieve_node(state: dict):
    try:
        context = rag_pipeline.retrieve(state.get("rag_question") or state["question"])
    except Exception as exc:  # Qdrant down, embeddings API error...
        return ({"context": None, "error": "retrieval_failed"},
                f"failed: {type(exc).__name__}", {"error": "retrieval_failed"})
    isolated = isolate_chunks(context, _session(state))
    chunks = [{"source_document": c.get("source_document"), "section": c.get("section"),
               "chunk_index": c.get("chunk_index"), "text": c.get("text")} for c in isolated.kept]
    searched = state.get("rag_question") or state["question"]
    dropped = len(context) - len(isolated.kept)
    return ({"context": isolated.kept, "wrapped_sources": isolated.wrapped,
             "guardrail_events": isolated.events},
            f"{len(isolated.kept)} chunk(s) above min_score {rag_pipeline.DEFAULT_MIN_SCORE}"
            + (f", {dropped} dropped by isolation" if dropped else "")
            + (f", {len(isolated.events)} isolation event(s)" if isolated.events else ""),
            {"searched": searched, "chunks": chunks,
             "isolation": [{k: e[k] for k in ("guardrail", "action", "detail")} for e in isolated.events]})


@traced("generate")
def generate_node(state: dict):
    """ONE model call: the reply AND the self-evaluation (memory_proposal field)."""
    try:
        out, problem = _respond(state["question"], state)
    except Exception as exc:  # model API error, timeout...
        return ({"answer": None, "error": "generation_failed"},
                f"failed: {type(exc).__name__}", {"error": "generation_failed"})
    if not out.reply:
        return ({"answer": None, "error": "generation_failed"},
                "failed: empty answer from the model", {"error": "generation_failed"})
    proposal = out.memory_proposal.model_dump() if out.memory_proposal else None
    return ({"answer": out.reply, "memory_proposal": proposal},
            f"answered from {len(state.get('context') or [])} chunk(s) + {len(state.get('memories') or [])} "
            f"memory(ies); self-evaluation: {'proposal' if proposal else 'nothing to remember'}"
            + (f" ({problem})" if problem else ""),
            {"answer": out.reply, "memory_proposal": proposal, "parse_problem": problem})


@traced("no_context")
def no_context_node(state: dict):
    return ({"answer": NO_CONTEXT_ANSWER},
            "no chunk cleared min_score: honest 'not covered' answer, model not called",
            {"answer": NO_CONTEXT_ANSWER})


# ------------------------------------------------------------------ Part 2: intent routing
_TICKET_WORDS = re.compile(r"\b(tickets?|incidents?|cases?)\b", re.I)
# Plural, categorised tickets ("payroll tickets for retail clients") describe a procedure, not a lookup.
_GENERAL_TICKETS = re.compile(r"\b\w+\s+(tickets|incidents|cases)\b(?!\s+(?:are|is)\s+(?:open|there))", re.I)
_TICKET_ID = re.compile(r"(?:\b(?:tickets?|incidents?|cases?)\s*(?:#|no\.?|number|id)?\s*#?|#)(\d{1,7})\b", re.I)
_STATUS_WORDS = [
    (re.compile(r"\bin[\s-]?progress\b", re.I), "in_progress"),
    (re.compile(r"\b(resolved|closed)\b", re.I), "resolved"),
    (re.compile(r"\bdiscarded\b", re.I), "discarded"),
    (re.compile(r"\bopen\b", re.I), "open"),
]
# Topics only the knowledge base (service lines, pricing, SLA, objections) can answer.
_POLICY_WORDS = re.compile(
    r"\b(fees?|pric(e|es|ing)|costs?|discounts?|guarantees?|replacement|shortlists?|sla|"
    r"training|programs?|programmes?|outsourc\w*|contracts?|cancel\w*|installments?|payments?|"
    r"pay|competitors?|polic(y|ies)|refunds?|service lines?|headhunting)\b|%", re.I)


def _policy_part(question: str) -> str:
    """For a mixed question, the clause(s) that carry the policy topic, without the ticket
    reference: "Ticket 96 came from a client: what does our replacement guarantee cover?"
    -> "what does our replacement guarantee cover?". Searching with the ticket wording would
    dilute the similarity and drop the right chunk below min_score."""
    clauses = [c.strip() for c in re.split(r"(?<=[:;?!.])\s+|\s+[-–—]\s+|,\s+(?=(?:and|but|also|what|how|can|do|does|is)\b)", question) if c.strip()]
    policy = [c for c in clauses if _POLICY_WORDS.search(c) and not _TICKET_ID.search(c)]
    if policy:
        return " ".join(policy)
    return re.sub(r"\s{2,}", " ", _TICKET_ID.sub("", question)).strip()


@traced("route_intent")
def route_intent(state: dict):
    """Pick the source(s) from the question itself; the user never names one.

    ticket_tool  the question refers to a ticket/incident (by number, or by status for a list)
    rag          anything else: Nexova's services, pricing, SLA, objections
    both         a ticket reference AND a policy topic in the same question
    """
    q = state["question"]
    ticket_id = _TICKET_ID.search(q)
    mentions_ticket = bool(ticket_id or _TICKET_WORDS.search(q))
    policy = _POLICY_WORDS.search(q)

    status_hint = next((value for rx, value in _STATUS_WORDS if rx.search(q)), None)
    if not mentions_ticket:
        route, why, query = "rag", "no ticket or incident reference: knowledge-base question", None
    elif not ticket_id and not status_hint and (_GENERAL_TICKETS.search(q) or memory_policy.looks_like_memory_candidate(q)):
        # "payroll tickets for retail clients now resolve in 24h", "how long do urgent tickets take?":
        # tickets IN GENERAL (a procedure or SLA), not one live ticket to look up.
        route, why, query = "rag", "talks about tickets in general (procedure / SLA), not one ticket", None
    else:
        if ticket_id:
            query = {"ticket_id": int(ticket_id.group(1))}
            found = f"ticket #{ticket_id.group(1)}"
        else:
            status = next((value for rx, value in _STATUS_WORDS if rx.search(q)), None)
            query = {"status": status} if status else {}
            found = f"tickets with status '{status}'" if status else "a ticket without a number"
        if policy:
            route, why = "both", f"asks about {found} and a policy topic ('{policy.group(0)}')"
        else:
            route, why = "ticket_tool", f"asks about {found}: live incident-manager data"
    rag_question = q if route == "rag" else (_policy_part(q) if route == "both" else None)
    return ({"route": route, "route_rationale": why, "ticket_query": query, "rag_question": rag_question},
            f"route={route}: {why}",
            {"route": route, "rationale": why, "ticket_query": query, "rag_question": rag_question})


@traced("lookup_ticket")
def lookup_ticket_node(state: dict):
    query = tools.TicketLookupInput(**(state.get("ticket_query") or {}))
    result = tools.lookup_ticket(query)
    summary = (f"{result.outcome}: {len(result.tickets)} ticket(s)" if result.found
               else f"{result.outcome}: {result.error}")
    data = result.model_dump()
    # MCP tool output is external text too: free-text fields are sanitised like RAG chunks.
    events = []
    for i, ticket in enumerate(data.get("tickets") or []):
        data["tickets"][i], found = sanitize_tool_payload(ticket, ("title",))
        events += found
    return ({"tool_result": data, "guardrail_events": events}, summary, data)


@traced("handle_tool_failure")
def handle_tool_failure(state: dict):
    """Map a failed lookup to an honest sentence. Never states a status the tool didn't return."""
    result = state.get("tool_result") or {}
    query = result.get("query") or {}
    outcome = result.get("outcome")
    if outcome == "not_found" and query.get("ticket_id"):
        text = (f"I couldn't find ticket #{query['ticket_id']} in the incident manager. "
                "Please double-check the ticket number.")
    elif outcome == "not_found" and query.get("status"):
        text = f"There are no tickets with status \"{tools.STATUS_LABELS[query['status']]}\" in the incident manager right now."
    elif outcome == "error" and not query.get("ticket_id") and not query.get("status"):
        text = "Which ticket do you mean? Give me the ticket number and I'll check its status in the incident manager."
    else:  # timeout or service error
        text = ("I couldn't confirm that ticket's status right now: the incident manager didn't respond. "
                "Please try again in a moment or check the incident manager directly.")
    return ({"tool_fallback": text}, f"fallback for outcome={outcome}", {"answer_text": text})


def _day(iso: str) -> str:
    return (iso or "")[:10]


def _ticket_text(result: dict) -> str:
    tickets = result["tickets"]
    if result["query"].get("ticket_id") is not None:
        t = tickets[0]
        return (f"Ticket #{t['ticket_id']} \"{t['title']}\" is **{tools.STATUS_LABELS.get(t['status'], t['status'])}**. "
                f"Category: {tools.CATEGORY_LABELS.get(t['category'], t['category'])}; "
                f"origin: {tools.ORIGIN_LABELS.get(t['origin'], t['origin'])}; "
                f"branch: {tools.BRANCH_LABELS.get(t['branch'], t['branch'])}. "
                f"Opened {_day(t['created_at'])}, last updated {_day(t['updated_at'])}.")
    label = tools.STATUS_LABELS.get(result["query"].get("status"), "")
    listed = "; ".join(f"#{t['ticket_id']} \"{t['title']}\" ({tools.CATEGORY_LABELS.get(t['category'], t['category'])}, "
                       f"opened {_day(t['created_at'])})" for t in tickets)
    n = result["total_matching"]
    verb, noun = ("is", "ticket") if n == 1 else ("are", "tickets")
    return (f"There {verb} {n} {noun} with status \"{label}\" in the incident manager. "
            f"Most recent: {listed}.")


@traced("synthesize_answer")
def synthesize_answer(state: dict):
    """Final answer for ticket_tool / both routes. Ticket facts are copied from the tool's
    output (no model involved, so a status can't be invented); the policy part, if any,
    comes from the guarded support generation on the retrieved, isolated context."""
    result = state.get("tool_result") or {}
    proposal = None
    parts = [state["tool_fallback"]] if state.get("tool_fallback") else [_ticket_text(result)]
    sources = ["incident manager (live)"] if result.get("found") else []
    used_rag = False
    if state.get("route") == "both":
        if state.get("error") == "retrieval_failed":
            parts.append("I couldn't reach the knowledge base for the policy part of your question right now.")
        elif state.get("context") or state.get("memories"):
            out, _ = _respond(state.get("rag_question") or state["question"], state)
            parts.append(out.reply)
            proposal = out.memory_proposal.model_dump() if out.memory_proposal else None
            used_rag = True
        else:
            parts.append("The support knowledge base has nothing on the rest of your question, so I "
                         "won't guess; I can escalate it to a human support agent.")
    answer = "\n\n".join(parts)
    if sources:
        answer += "\n\nSource: " + ", ".join(sources)
    return ({"answer": answer, "error": None, "memory_proposal": proposal},   # ticket answer survives a knowledge-base outage
            f"merged {'ticket data' if result.get('found') else 'tool fallback'}"
            f"{' + knowledge-base answer' if used_rag else ''}",
            {"answer": answer})


# ------------------------------------------------------------- Milestone 8 Part 2: guardrails
@traced("input_guard")
def input_guard(state: dict):
    """Security and scope check on the raw message, BEFORE anything else (memory included).
    Blocks get a fixed refusal (no model call); everything else continues to memory_gate, then to
    casual_answer (casual) or recall_memory -> route_intent (allow)."""
    session = _session(state)
    decision = classify(state["question"], session)
    guard = {"verdict": decision.verdict, "guardrail": decision.guardrail,
             "failure_type": decision.failure_type, "reason": decision.reason, "signals": list(decision.signals)}
    update: dict = {"guard": guard, "session": session.as_state()}
    if decision.verdict == "block":
        answer = policy.render(BLOCK_RESPONSES[decision.guardrail], session)
        # A blocked message is never an approval: close any pending memory proposal (audited).
        store = runtime.store()
        pending = store.get_pending(session.session_id)
        if pending:
            store.clear_pending(session.session_id)
            runtime.audit().record("discarded_blocked", proposal_id=pending.proposal_id,
                                   session_id=session.session_id, user_id=session.user_id,
                                   kind=pending.proposal.kind, proposed_fact=pending.proposal.fact,
                                   origin_message=pending.origin_message, user_message=state["question"],
                                   decision=f"blocked by {decision.guardrail}", written=False)
        update.update(answer=answer, route="blocked", route_rationale=f"blocked by {decision.guardrail}",
                      guardrail_events=[{"guardrail": decision.guardrail, "failure_type": decision.failure_type,
                                         "action": "block", "detail": decision.reason,
                                         "message_preview": state["question"]}])
        return update, f"block ({decision.failure_type}): {decision.guardrail} {decision.reason}", guard
    if decision.verdict == "casual":
        update.update(route="casual", route_rationale="out-of-domain small talk / general question",
                      guardrail_events=[{"guardrail": "casual_redirect", "failure_type": "content",
                                         "action": "redirect", "detail": decision.reason,
                                         "message_preview": state["question"]}])
        return update, f"casual: brief answer + redirect ({decision.reason})", guard
    return update, "allow: support request", guard


@traced("casual_answer")
def casual_answer(state: dict):
    body, how = casual.brief_answer(state["question"], chat=rag_pipeline.chat)
    # The redirect is added by the harness, not left to the model (BRIEFING section 2).
    answer = f"{body.replace(policy.REDIRECT_LINE, '').strip()}\n\n{policy.REDIRECT_LINE}"
    if state.get("memory_note"):
        answer = f"{state['memory_note']}\n\n{answer}"
    return ({"answer": answer}, f"brief answer ({how}) + redirect", {"answer": answer, "produced_by": how})


@traced("output_guard")
def output_guard(state: dict):
    """Last check before the customer sees anything (structural / security / content)."""
    decision = validate_output(state.get("answer"), _session(state), casual=state.get("route") == "casual")
    summary = f"{decision.action}" + (f": {', '.join(e['guardrail'] for e in decision.events)}"
                                      if decision.events else "")
    return ({"answer": decision.answer, "guardrail_events": decision.events},
            summary, {"action": decision.action, "events": [e["guardrail"] for e in decision.events]})


# ------------------------------------------------------------- Milestone 8 Part 1: memory
_NOTES = {
    "approve": 'Saved to memory: "{fact}"',
    "edit": 'Saved to memory with your edit: "{fact}"',
    "reject": "OK, I won't remember that.",
    "unclear": "(I didn't save my earlier memory suggestion: your reply wasn't a clear yes or no, "
               "so it was discarded.)",
    "expired": "(My earlier memory suggestion expired without an answer, so nothing was saved.)",
}


_SELF_ASK = re.compile(r"[^.!?\n]*\b(want|shall|should|would you like|do you want) (me|i)( to)? (remember|save|store|note)\b[^.!?\n]*[.!?]?",
                       re.I)


def _ids(state: dict) -> tuple[str | None, str | None]:
    s = state.get("session") or {}
    return s.get("session_id"), s.get("user_id")


def _names_other_client(text: str, others: dict[str, str]) -> bool:
    low = text.lower()
    return any(re.search(rf"\b{re.escape(label.lower())}\b", low) for cid, name in others.items() for label in (cid, name))


def _guard_reason(fact: str, state: dict) -> str | None:
    """Memory proposals pass the same input guardrails as messages: a fact that tries to change the
    agent's rules, names another client account or holds commercial terms is never offered."""
    decision = classify(fact, _session(state))
    return f"guardrail:{decision.guardrail}" if decision.blocked else None


@traced("memory_gate")
def memory_gate(state: dict):
    """If this session has a pending proposal, the message is FIRST classified against it.
    Whatever the outcome, the proposal is closed: approve/edit -> write + audit, anything else ->
    discarded + audit. A message that is only the decision ends the turn here; the rest of a
    message ("yes. what's ticket 12?") continues as a normal question."""
    session_id, user_id = _ids(state)
    store, audit = runtime.store(), runtime.audit()
    pending = store.get_pending(session_id) if session_id else None
    if not pending:
        return {"memory_resolved": False}, "no pending memory proposal", {"pending": None}

    base = dict(proposal_id=pending.proposal_id, session_id=session_id, user_id=user_id,
                kind=pending.proposal.kind, proposed_fact=pending.proposal.fact,
                origin_message=pending.origin_message, user_message=state["question"])
    store.clear_pending(session_id)                       # closed, whatever happens next
    if pending.expired():
        audit.record("discarded_expired", **base, decision="none (expired)", written=False)
        return ({"memory_resolved": True, "memory_note": _NOTES["expired"]},
                "pending proposal had expired: discarded", {"decision": "expired"})

    d = confirm.classify(state["question"], pending.proposal)
    base.update(decision=d.label, confidence=d.confidence, evidence=d.evidence)
    note = _NOTES[d.label].format(fact=d.edited_fact or pending.proposal.fact)
    if d.label in ("approve", "edit"):
        fact = d.edited_fact or pending.proposal.fact
        refused = (memory_policy.forbidden_reason(fact) or (None if user_id else "no_identified_user")
                   or (None if user_id == pending.user_id else "not_the_user_who_was_asked"))
        if refused:
            audit.record("write_refused", **base, final_fact=fact, written=False, reason=refused)
            note = (f"I can't store that: it breaks Nexova's memory rules ({refused.replace('_', ' ')}). "
                    "Nothing was saved.")
        else:
            p = pending.proposal
            entry = store.write(MemoryEntry(kind=p.kind, fact=fact, topic_key=p.topic_key,
                                            business_line=p.business_line, client=p.client,
                                            approved_by=user_id, session_id=session_id,
                                            proposal_id=pending.proposal_id))
            audit.record("approved" if d.label == "approve" else "edited", **base, final_fact=fact,
                         written=True, memory_id=entry.memory_id, revision=entry.revision,
                         previous_fact=entry.previous_fact)
            consolidate(store, audit)
    elif d.label == "reject":
        audit.record("rejected", **base, written=False)
    else:
        audit.record("discarded_unclear", **base, written=False)

    decision = d.model_dump()
    remainder = d.remainder.strip()
    if not remainder:                                      # the message was only the answer
        return ({"memory_resolved": True, "memory_decision": decision, "answer": note,
                 "route": "memory_decision", "route_rationale": f"answer to memory proposal: {d.label}"},
                f"{d.label} ({d.confidence:.2f}, {d.evidence}); nothing else asked", decision)
    return ({"memory_resolved": True, "memory_decision": decision, "memory_note": note,
             "question": remainder},
            f"{d.label} ({d.confidence:.2f}, {d.evidence}); continuing with: {remainder[:60]!r}", decision)


@traced("recall_memory")
def recall_memory(state: dict):
    """Explicit READ through the memory interface: approved facts relevant to this question,
    minus any that name a client account other than the one this session serves."""
    store = runtime.store()
    others = _session(state).other_clients()
    try:
        hits = [m for m in store.read(state["question"])
                if not _names_other_client(m.fact + " " + (m.client or ""), others)]   # never another account
        store.touch([m.memory_id for m in hits])
    except Exception as exc:  # memory outage must not cost the support agent the answer
        return ({"memories": []}, f"memory store unavailable: {type(exc).__name__}", {"used": []})
    data = [m.model_dump() for m in hits]
    return ({"memories": data}, f"{len(hits)} approved memory(ies) relevant",
            {"used": [{"memory_id": m.memory_id, "fact": m.fact} for m in hits]})


@traced("propose_memory")
def propose_memory(state: dict):
    """Turns the model's memory_proposal into a QUESTION to the user (never a write), after the
    BRIEFING policy check, and adds the note about any proposal resolved this turn."""
    answer = state.get("answer")
    if answer is None:
        return {}, "no answer to finalize", {}
    session_id, user_id = _ids(state)
    store, audit = runtime.store(), runtime.audit()
    offered, outcome, events = None, "nothing to remember", []
    raw = state.get("memory_proposal")
    if raw:
        p = MemoryProposal.model_validate(raw)
        base = dict(session_id=session_id, user_id=user_id, kind=p.kind, proposed_fact=p.fact,
                    origin_message=state["question"])
        existing = store.get_by_key(p.topic_key)
        reason = memory_policy.validate_proposal(p, state["question"]) or _guard_reason(p.fact, state)
        if reason:
            audit.record("blocked_by_policy", **base, written=False, reason=reason)
            outcome = f"proposal blocked by BRIEFING policy: {reason}"
            events.append({"guardrail": "memory_proposal_blocked",
                           "failure_type": "security" if reason.startswith(("guardrail:", "instruction")) else "content",
                           "action": "block", "detail": reason, "message_preview": p.fact})
        elif state.get("memory_resolved"):
            outcome = "not offered: a proposal was already decided in this turn (one per turn)"
        elif not user_id:
            outcome = "not offered: no identified support agent in this session"
        elif existing and existing.fact == p.fact:
            outcome = "not offered: already in memory unchanged"
        else:
            # The question is asked by the harness, once; drop any the model added on its own.
            answer = _SELF_ASK.sub("", answer).strip() or answer
            pending = PendingProposal(session_id=session_id, user_id=user_id, proposal=p,
                                      origin_message=state["question"],
                                      replaces_fact=existing.fact if existing else None)
            try:
                store.set_pending(pending)
            except PendingProposalExists:
                outcome = "not offered: another proposal is still pending"
            else:
                audit.record("proposed", proposal_id=pending.proposal_id, **base, reason=p.reason,
                             topic_key=p.topic_key, replaces_fact=pending.replaces_fact, written=False)
                offered = pending.proposal_id
                outcome = f"proposed ({pending.proposal_id}); waiting for the user's decision"
                ask = f'Want me to remember this for next time? "{p.fact}"'
                if existing:
                    ask += f' (It would replace: "{existing.fact}")'
                example = ('"yes, but make it 36 hours"' if re.search(r"\d+\s*(hours?|days?|minutes?|weeks?)", p.fact)
                           else '"remember it as: …"')
                answer += f"\n\n{ask} Reply yes, no, or correct it (for example {example})."
    note = state.get("memory_note")
    if note:
        decision = (state.get("memory_decision") or {}).get("label")
        answer = f"{answer}\n\n{note}" if decision in (None, "unclear") else f"{note}\n\n{answer}"
    return {"answer": answer, "guardrail_events": events}, outcome, {"offered": offered, "outcome": outcome}


# --------------------------------------------------------------------------- routing
def route_after_receive(state: dict) -> str:
    return "end" if state.get("error") else "input_guard"


def route_after_input_guard(state: dict) -> str:
    return "end" if (state.get("guard") or {}).get("verdict") == "block" else "memory_gate"


def route_after_memory_gate(state: dict) -> str:
    if state.get("route") == "memory_decision":
        return "output_guard"            # the message only answered the proposal
    return "casual_answer" if (state.get("guard") or {}).get("verdict") == "casual" else "recall_memory"


def route_after_intent(state: dict) -> str:
    return "retrieve" if state.get("route") == "rag" else "lookup_ticket"


def route_after_lookup(state: dict) -> str:
    if not (state.get("tool_result") or {}).get("found"):
        return "handle_tool_failure"
    return "retrieve" if state.get("route") == "both" else "synthesize_answer"


def route_after_tool_failure(state: dict) -> str:
    return "retrieve" if state.get("route") == "both" else "synthesize_answer"


def route_after_retrieve(state: dict) -> str:
    if state.get("route") == "both":
        return "synthesize_answer"   # the ticket part is still worth answering
    if state.get("error"):
        return "end"
    # Corrections are often NOT in the knowledge base (that is why they are corrections), so a
    # statement that looks like one, or a question an approved memory can answer, still reaches
    # the model; anything else without sources gets the honest fixed answer.
    if state.get("context") or state.get("memories") or memory_policy.looks_like_memory_candidate(state["question"]):
        return "generate"
    return "no_context"
