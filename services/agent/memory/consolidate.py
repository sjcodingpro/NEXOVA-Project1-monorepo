"""Consolidation and cleanup: memory never grows without limit.

Policy (why: docs/agent/MEMORY.md "Consolidation and cleanup"):

1. Same topic, one fact       write() already upserts by topic_key, so a corrected SLA REPLACES
                              the old one (revision + previous_fact kept) instead of adding a
                              contradicting second entry.
2. Near-duplicates merged     same kind + business line + client and >= 0.6 word overlap
                              (Jaccard): the newest fact is kept, the older one removed.
3. Time to live               an entry not used or re-approved for MAX_AGE_DAYS (120) expires.
                              Escalation procedures and SLAs are revised every few months; a fact
                              nobody has needed in a quarter is more likely stale than useful.
4. Cap per business line      at most MAX_PER_LINE (150) entries per line; the least used / oldest
                              are evicted first. 30 support agents produce a few corrections a
                              week, so the cap is only a safety net against abuse or a bug.
5. Stale pending proposals    a proposal nobody answered within PENDING_TTL (30 min) is discarded
                              (rejection by default) and audited.

Every removal is written to the audit log. Runs after every approved write (cheap) and on demand:
    uv run python -m services.agent.memory consolidate
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from services.agent.memory.audit import AuditLog
from services.agent.memory.schemas import MemoryEntry, parse_iso, utcnow
from services.agent.memory.store import MemoryStore, tokens

MAX_AGE_DAYS = 120
MAX_PER_LINE = 150
NEAR_DUPLICATE = 0.6


def _jaccard(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _last_seen(e: MemoryEntry) -> datetime:
    return max(parse_iso(e.updated_at), parse_iso(e.last_used_at) if e.last_used_at else parse_iso(e.updated_at))


def consolidate(store: MemoryStore, audit: AuditLog, *, now: datetime | None = None) -> dict:
    now = now or utcnow()
    report = {"expired": [], "merged": [], "evicted": [], "pending_discarded": []}

    # 5. stale pending proposals
    for p in store.list_pending():
        if p.expired(now):
            store.clear_pending(p.session_id)
            audit.record("discarded_expired", proposal_id=p.proposal_id, session_id=p.session_id,
                         user_id=p.user_id, proposed_fact=p.proposal.fact, decision="none (no answer)",
                         written=False, reason="nobody answered within the pending TTL")
            report["pending_discarded"].append(p.proposal_id)

    # 3. time to live
    for e in store.list():
        if now - _last_seen(e) > timedelta(days=MAX_AGE_DAYS):
            store.delete(e.memory_id)
            audit.record("expired", memory_id=e.memory_id, fact=e.fact, written=False,
                         reason=f"not used or re-approved for {MAX_AGE_DAYS} days")
            report["expired"].append(e.memory_id)

    # 2. near-duplicates (newest wins)
    groups: dict[tuple, list[MemoryEntry]] = defaultdict(list)
    for e in store.list():                         # list() is newest first
        groups[(e.kind, e.business_line, (e.client or "").lower())].append(e)
    for entries in groups.values():
        kept: list[MemoryEntry] = []
        for e in entries:
            twin = next((k for k in kept if _jaccard(k.fact, e.fact) >= NEAR_DUPLICATE), None)
            if twin:
                store.delete(e.memory_id)
                audit.record("merged", memory_id=e.memory_id, kept_memory_id=twin.memory_id,
                             fact=e.fact, kept_fact=twin.fact, written=False,
                             reason="near-duplicate of a newer approved memory")
                report["merged"].append(e.memory_id)
            else:
                kept.append(e)

    # 4. cap per business line
    per_line: dict[str, list[MemoryEntry]] = defaultdict(list)
    for e in store.list():
        per_line[e.business_line].append(e)
    for line, entries in per_line.items():
        if len(entries) > MAX_PER_LINE:
            entries.sort(key=lambda e: (e.use_count, _last_seen(e)))
            for e in entries[:len(entries) - MAX_PER_LINE]:
                store.delete(e.memory_id)
                audit.record("evicted", memory_id=e.memory_id, fact=e.fact, written=False,
                             reason=f"over the {MAX_PER_LINE}-entry cap for {line}; least used / oldest")
                report["evicted"].append(e.memory_id)
    report["remaining"] = len(store.list())
    return report
