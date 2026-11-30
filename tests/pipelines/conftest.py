"""Shared fixtures for tests/pipelines."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_agent_logs(monkeypatch, tmp_path):
    """No test writes agent traces or guardrail events into the repo's data/ folder."""
    monkeypatch.setenv("AGENT_TRACE_PATH", str(tmp_path / "runs.jsonl"))
    monkeypatch.setenv("AGENT_GUARDRAIL_LOG_PATH", str(tmp_path / "guardrails.jsonl"))
