"""Which memory store and audit log the agent uses.

    AGENT_MEMORY_REDIS_URL   set -> RedisMemoryStore (Docker: redis://redis:6379/2)
                             unset -> InMemoryMemoryStore (lost on restart; local only)
    AGENT_MEMORY_AUDIT_PATH  audit JSONL (default: next to the run traces)

Tests call use(store, audit) to inject fakes; reset() goes back to the env configuration.
"""
from __future__ import annotations

import logging
import os

from services.agent.memory.audit import AuditLog
from services.agent.memory.store import InMemoryMemoryStore, MemoryStore, RedisMemoryStore

logger = logging.getLogger(__name__)
_store: MemoryStore | None = None
_audit: AuditLog | None = None


def store() -> MemoryStore:
    global _store
    if _store is None:
        url = os.environ.get("AGENT_MEMORY_REDIS_URL")
        if url:
            _store = RedisMemoryStore.from_url(url)
        else:
            logger.warning("AGENT_MEMORY_REDIS_URL not set: agent memory is in-process and is lost on restart")
            _store = InMemoryMemoryStore()
    return _store


def audit() -> AuditLog:
    global _audit
    if _audit is None:
        _audit = AuditLog()
    return _audit


def use(store_: MemoryStore | None = None, audit_: AuditLog | None = None) -> None:
    global _store, _audit
    _store, _audit = store_, audit_


def reset() -> None:
    use(None, None)
