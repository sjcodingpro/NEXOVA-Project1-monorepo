"""Persistent, user-approved memory for the Nexova support agent (Milestone 8 Part 1, ticket MEM-092).

Same LangGraph agent, one extra self-evaluation field. Nothing is ever written without an
explicit, classified decision from the user:

    generate        one model call returns {"reply", "memory_proposal"}       (self_eval.py)
    propose_memory  BRIEFING policy check -> ask the user -> ONE pending proposal  (policy.py, store.py)
    memory_gate     next message classified approve / reject / edit / unclear  (confirm.py)
                    approve / edit -> write through the interface; anything else -> discard
    recall_memory   approved facts are READ through the interface on later turns
    audit           every proposal and every outcome, approved or not             (audit.py)
    consolidate     dedupe, near-duplicate merge, TTL, per-line cap, stale pendings (consolidate.py)

Modules:
    schemas.py      MemoryProposal, TurnOutput, MemoryEntry, PendingProposal, Decision
    policy.py       what Nexova may and may NEVER remember (BRIEFING)
    store.py        MemoryStore interface + RedisMemoryStore + InMemoryMemoryStore
    audit.py        append-only JSONL audit log
    confirm.py      intent classifier for the user's answer to a pending proposal
    self_eval.py    structured single-call self-evaluation (+ prompt)
    consolidate.py  cleanup cycle; also `python -m services.agent.memory consolidate`
    runtime.py      which store / audit log the agent uses (env-configured, swappable in tests)
"""
