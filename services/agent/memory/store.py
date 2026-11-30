"""Explicit read/write memory interface + two backends.

The agent never "remembers" by growing its system prompt. It calls this interface:

    read(query)         approved facts relevant to the question (keyword overlap, newest first)
    write(entry)        upsert by topic_key: an approved UPDATE replaces the old fact (revision+1,
                        previous_fact kept) instead of piling up a second, contradicting entry
    get / delete / list / touch
    get_pending / set_pending / clear_pending / list_pending
                        the ONE open proposal per session (set_pending refuses a second one)

Backends:
    RedisMemoryStore    production. Its OWN Redis database (AGENT_MEMORY_REDIS_URL, default db 2;
                        Celery uses db 0) under the `nexova:agent_memory:*` prefix. Never Qdrant,
                        never the `*_knowledge` RAG collection: RAG stays a read-only tool.
    InMemoryMemoryStore local runs without Redis and unit tests.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Protocol

from services.agent.memory.schemas import MemoryEntry, PendingProposal, iso, utcnow

KEY_PREFIX = "nexova:agent_memory"
_STOP = set("""a an the and or of to for in on at by with from is are was were be been it its this that
these those as not no but if then than so do does did can could should would will just about into over
our your their my we you they i me us them what which who when where why how there here also very now
please thanks thank""".split())
# Words in almost every support message carry no topic: two memories about "tickets" from
# "clients" are not related because of those words (review finding: the payroll SLA was being
# recalled for a question about urgent premium tickets).
_GENERIC = set("""ticket tickets client clients customer customers incident incidents case cases nexova support
agent agents team go goes going take takes taking get gets need needs one new old""".split())


class PendingProposalExists(RuntimeError):
    """A second proposal was attempted while one is still open (rubric: one at a time)."""


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words
            if w not in _STOP and w not in _GENERIC and len(w) > 2}


def relevance(query: str, entry: MemoryEntry) -> int:
    q = tokens(query)
    haystack = tokens(entry.fact) | tokens(entry.topic_key.replace(":", " ")) | tokens(entry.client or "")
    return len(q & haystack)


MIN_OVERLAP = 2   # two shared content words: "payroll" alone is not enough to inject a memory


class MemoryStore(Protocol):
    def read(self, query: str, *, limit: int = 5) -> list[MemoryEntry]: ...
    def write(self, entry: MemoryEntry) -> MemoryEntry: ...
    def get(self, memory_id: str) -> MemoryEntry | None: ...
    def get_by_key(self, topic_key: str) -> MemoryEntry | None: ...
    def delete(self, memory_id: str) -> bool: ...
    def list(self) -> list[MemoryEntry]: ...
    def touch(self, memory_ids: list[str]) -> None: ...
    def get_pending(self, session_id: str) -> PendingProposal | None: ...
    def set_pending(self, pending: PendingProposal) -> None: ...
    def clear_pending(self, session_id: str) -> None: ...
    def list_pending(self) -> list[PendingProposal]: ...


class _Base:
    """Read / upsert logic shared by both backends; subclasses only move bytes."""

    def _all(self) -> list[MemoryEntry]: raise NotImplementedError
    def _put(self, entry: MemoryEntry) -> None: raise NotImplementedError

    def read(self, query: str, *, limit: int = 5) -> list[MemoryEntry]:
        scored = [(relevance(query, e), e.updated_at, e) for e in self._all()]
        hits = [x for x in scored if x[0] >= MIN_OVERLAP]
        hits.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [e for _, _, e in hits[:limit]]

    def list(self) -> list[MemoryEntry]:
        return sorted(self._all(), key=lambda e: e.updated_at, reverse=True)

    def get_by_key(self, topic_key: str) -> MemoryEntry | None:
        return next((e for e in self._all() if e.topic_key == topic_key), None)

    def write(self, entry: MemoryEntry) -> MemoryEntry:
        existing = self.get_by_key(entry.topic_key)
        if existing:
            if existing.fact == entry.fact:
                entry = existing.model_copy(update={"updated_at": iso(utcnow()),
                                                    "approved_by": entry.approved_by,
                                                    "proposal_id": entry.proposal_id})
            else:
                entry = entry.model_copy(update={
                    "memory_id": existing.memory_id, "created_at": existing.created_at,
                    "revision": existing.revision + 1, "previous_fact": existing.fact,
                    "use_count": existing.use_count, "updated_at": iso(utcnow())})
        self._put(entry)
        return entry

    def touch(self, memory_ids: list[str]) -> None:
        now = iso(utcnow())
        for mid in memory_ids:
            e = self.get(mid)
            if e:
                self._put(e.model_copy(update={"last_used_at": now, "use_count": e.use_count + 1}))


class InMemoryMemoryStore(_Base):
    def __init__(self):
        self._entries: dict[str, MemoryEntry] = {}
        self._pending: dict[str, PendingProposal] = {}
        self._lock = threading.Lock()

    def _all(self): return list(self._entries.values())
    def _put(self, entry):
        with self._lock:
            self._entries[entry.memory_id] = entry
    def get(self, memory_id): return self._entries.get(memory_id)
    def delete(self, memory_id): return self._entries.pop(memory_id, None) is not None
    def get_pending(self, session_id): return self._pending.get(session_id)
    def clear_pending(self, session_id): self._pending.pop(session_id, None)
    def list_pending(self): return list(self._pending.values())

    def set_pending(self, pending):
        with self._lock:
            if pending.session_id in self._pending:
                raise PendingProposalExists(pending.session_id)
            self._pending[pending.session_id] = pending


class RedisMemoryStore(_Base):
    """Two hashes: entries (memory_id -> JSON) and pending (session_id -> JSON). HSETNX makes
    "only one pending proposal per session" atomic even with several API workers."""

    def __init__(self, client, prefix: str = KEY_PREFIX):
        self.r = client
        self.entries_key = f"{prefix}:entries"
        self.pending_key = f"{prefix}:pending"

    @classmethod
    def from_url(cls, url: str) -> "RedisMemoryStore":
        import redis

        return cls(redis.Redis.from_url(url, decode_responses=True))

    def _all(self):
        return [MemoryEntry.model_validate_json(v) for v in self.r.hvals(self.entries_key)]

    def _put(self, entry):
        self.r.hset(self.entries_key, entry.memory_id, entry.model_dump_json())

    def get(self, memory_id):
        raw = self.r.hget(self.entries_key, memory_id)
        return MemoryEntry.model_validate_json(raw) if raw else None

    def delete(self, memory_id):
        return bool(self.r.hdel(self.entries_key, memory_id))

    def get_pending(self, session_id):
        raw = self.r.hget(self.pending_key, session_id)
        return PendingProposal.model_validate_json(raw) if raw else None

    def set_pending(self, pending):
        if not self.r.hsetnx(self.pending_key, pending.session_id, pending.model_dump_json()):
            raise PendingProposalExists(pending.session_id)

    def clear_pending(self, session_id):
        self.r.hdel(self.pending_key, session_id)

    def list_pending(self):
        return [PendingProposal.model_validate_json(v) for v in self.r.hvals(self.pending_key)]


def dump(entries: list[MemoryEntry]) -> str:
    return json.dumps([e.model_dump() for e in entries], indent=2, ensure_ascii=False)
