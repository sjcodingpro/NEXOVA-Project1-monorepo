"""Shared fixtures for tests/pipelines."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture(autouse=True)
def _isolated_agent_state(monkeypatch, tmp_path):
    """No test writes traces, guardrail events or memory audits into the repo, and every test
    starts with an empty memory store (no Redis needed: InMemoryMemoryStore implements the same
    interface)."""
    monkeypatch.setenv("AGENT_TRACE_PATH", str(tmp_path / "runs.jsonl"))
    monkeypatch.setenv("AGENT_GUARDRAIL_LOG_PATH", str(tmp_path / "guardrails.jsonl"))
    monkeypatch.setenv("AGENT_MEMORY_AUDIT_PATH", str(tmp_path / "memory_audit.jsonl"))
    monkeypatch.delenv("AGENT_MEMORY_REDIS_URL", raising=False)
    monkeypatch.delenv("AGENT_DEFAULT_USER_ID", raising=False)
    from services.agent.memory import runtime
    from services.agent.memory.audit import AuditLog
    from services.agent.memory.store import InMemoryMemoryStore

    runtime.use(InMemoryMemoryStore(), AuditLog(tmp_path / "memory_audit.jsonl"))
    yield
    runtime.reset()
