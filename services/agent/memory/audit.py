"""Append-only audit log: every proposal and every outcome, whether or not anything was written.

One JSON line per event in AGENT_MEMORY_AUDIT_PATH (default: memory_audit.jsonl next to the run
traces). Events:

    proposed            the agent asked the user (proposal_id, fact, origin message)
    blocked_by_policy   a model proposal broke a BRIEFING rule: never shown to the user
    approved / edited   the user's classified decision; written=True + memory_id
    rejected            the user said no; nothing written
    discarded_unclear   no confident decision (topic change, ambiguity): rejection by default
    discarded_expired   nobody answered within the pending TTL
    write_refused       the user approved, but the (edited) fact breaks a BRIEFING rule
    expired / merged / evicted   consolidation removed an entry (consolidate.py)

Nothing in this file is ever rewritten or deleted by the agent.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from services.agent.memory.schemas import iso, utcnow
from services.agent.tracing import trace_path

_lock = threading.Lock()


class AuditLog:
    def __init__(self, path: Path | None = None):
        self._path = path

    @property
    def path(self) -> Path:
        if self._path:
            return self._path
        env = os.environ.get("AGENT_MEMORY_AUDIT_PATH")
        return Path(env) if env else trace_path().parent / "memory_audit.jsonl"

    def record(self, event: str, **fields) -> dict:
        row = {"timestamp": iso(utcnow()), "event": event, **fields}
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock, path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def read(self, *, session_id: str | None = None, proposal_id: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [r for r in rows
                if (session_id is None or r.get("session_id") == session_id)
                and (proposal_id is None or r.get("proposal_id") == proposal_id)]
