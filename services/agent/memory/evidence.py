"""Run the two required evidence cycles through the REAL agent graph and print a transcript.

    Cycle A  correction -> proposal -> "yes" -> written + audited -> NEW session reuses the fact
    Cycle B  correction -> proposal -> "no"  -> discarded + audited -> memory unchanged

    uv run python -m services.agent.memory.evidence              # deterministic: Redis protocol via
                                                                 # fakeredis + a scripted model that
                                                                 # stands in for the LLM
    uv run python -m services.agent.memory.evidence --live       # your real model (RAG_* env vars),
                                                                 # Qdrant, MCP server and Redis
                                                                 # (AGENT_MEMORY_REDIS_URL)

The deterministic mode exercises everything except the model's wording: graph, routing, policy,
classifier, Redis store, audit and consolidation are the production code.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

CYCLE_A = [
    ("sess-evidence-a1", "agent-maria",
     "Actually payroll tickets for retail clients now resolve in 24 hours, not 48 like the old SLA said."),
    ("sess-evidence-a1", "agent-maria", "Yes, remember that."),
    ("sess-evidence-a2", "agent-jon", "How long do payroll tickets for retail clients take to resolve?"),
]
CYCLE_B = [
    ("sess-evidence-b1", "agent-maria",
     "Tickets flagged 'urgent' from premium-contract clients should go straight to a senior agent, "
     "not the general queue — that changed this month."),
    ("sess-evidence-b1", "agent-maria", "No, don't save that."),
    ("sess-evidence-b2", "agent-jon", "Where do urgent tickets from premium-contract clients go?"),
]


def scripted_model(system_prompt: str, user_message: str) -> str:
    """Stand-in for the LLM: same JSON contract as the real model."""
    import re

    msg = user_message.split("Support agent's message:\n", 1)[-1].lower()
    memories = re.findall(r"<approved_memory[^>]*>(.*?)</approved_memory>", user_message)
    if msg.startswith(("how long", "where do")):
        hit = next((m for m in memories if any(w in m.lower() for w in ("payroll", "urgent"))), None)
        reply = f"According to the team's approved memory: {hit}" if hit else \
            "I don't have that in the knowledge base or in the team's approved memory."
        return json.dumps({"reply": reply, "memory_proposal": None})
    if "payroll" in msg:
        prop = {"kind": "escalation_procedure", "topic_key": "sla:payroll:retail",
                "fact": "Payroll tickets for retail clients now resolve in 24 hours (the old SLA said 48).",
                "reason": "A support agent corrected an outdated SLA."}
    else:
        prop = {"kind": "escalation_procedure", "topic_key": "routing:urgent:premium",
                "fact": "Urgent tickets from premium-contract clients go straight to a senior agent, not the general queue.",
                "reason": "Routing rule changed this month."}
    return json.dumps({"reply": "Thanks, I've noted that for this conversation.", "memory_proposal": prop})


def run(live: bool = False) -> str:
    from langgraph.checkpoint.memory import MemorySaver

    from data.pipelines import rag
    from services.agent import graph as agent_graph
    from services.agent import llm
    from services.agent.memory import runtime
    from services.agent.memory.audit import AuditLog
    from services.agent.memory.store import RedisMemoryStore

    if not live:
        import fakeredis

        tmp = Path(tempfile.mkdtemp(prefix="memory-evidence-"))
        runtime.use(RedisMemoryStore(fakeredis.FakeRedis(decode_responses=True)), AuditLog(tmp / "memory_audit.jsonl"))
        llm.chat_json = scripted_model
        rag.retrieve = lambda q: []                    # corrections are, by definition, not in the KB
    graph = agent_graph.build_graph(MemorySaver())
    store, audit = runtime.store(), runtime.audit()
    out = [f"Mode: {'LIVE (real model + Redis)' if live else 'deterministic (fakeredis + scripted model)'}\n"]

    for title, turns in (("Cycle A — approved, then reused in a new session", CYCLE_A),
                         ("Cycle B — rejected, memory unchanged", CYCLE_B)):
        out.append(f"## {title}\n")
        before = len(store.list())
        for session, user, message in turns:
            r = agent_graph.run_agent(message, session_id=session, user_id=user, graph=graph, persist=False)
            out.append(f"**{user}** ({session}): {message}\n")
            out.append(f"**agent** [nodes: {' → '.join(r['node_order'])}]\n")
            out.append("> " + r["answer"].replace("\n", "\n> ") + "\n")
            if r["memory"]["decision"]:
                d = r["memory"]["decision"]
                out.append(f"_classified: **{d['label']}** (confidence {d['confidence']}, {d['evidence']})_\n")
            if r["memory"]["recalled"]:
                out.append(f"_recalled memory: {', '.join(r['memory']['recalled'])}_\n")
        sessions = {t[0] for t in turns}
        out.append(f"Memory entries before → after: {before} → {len(store.list())}\n")
        out.append("Audit trail:\n```json")
        out += [json.dumps({k: v for k, v in row.items() if k in (
            "timestamp", "event", "proposal_id", "session_id", "user_id", "proposed_fact", "final_fact",
            "user_message", "decision", "confidence", "written", "memory_id")}, ensure_ascii=False)
            for row in audit.read() if row.get("session_id") in sessions]
        out.append("```\n")
    out.append("## Final memory store\n```json")
    out.append(json.dumps([e.model_dump(include={"memory_id", "kind", "fact", "topic_key", "approved_by",
                                                 "proposal_id", "use_count", "revision"}) for e in store.list()],
                          indent=2, ensure_ascii=False))
    out.append("```")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="use the real model, KB, MCP server and Redis")
    print(run(parser.parse_args(argv).live))


if __name__ == "__main__":
    main()
