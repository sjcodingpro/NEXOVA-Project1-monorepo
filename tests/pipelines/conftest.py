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


@pytest.fixture
def agent_api(monkeypatch):
    """The /agent routes, and a function that says who is signed in: as_user("admin") or as_user("user", 7)."""
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")  # never the real database
    monkeypatch.setenv("JWT_SECRET_KEY", "test-key-for-pytest-only-0123456789abcdef")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "services" / "api"))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.agent.router import router
    from app.auth.security import get_current_user

    app = FastAPI()
    app.include_router(router)

    def as_user(role: str, user_id: int = 1) -> None:
        app.dependency_overrides[get_current_user] = lambda: {"id": user_id, "role": role}

    return TestClient(app), as_user
