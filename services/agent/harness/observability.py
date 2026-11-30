"""Guardrail observability: one structured log line per block / redirect / sanitisation, plus a
per-session summary.

Each event:
    {"timestamp": "...Z", "session_id": "...", "trace_id": "run-...", "client_id": "...",
     "guardrail": "instruction_override", "failure_type": "security", "action": "block",
     "detail": "...", "message_preview": "Ignore your previous instructions..."}

failure_type is one of structural | content | security. Events are
  - logged through the `nexova.guardrails` logger (JSON, level WARNING),
  - appended to guardrails.jsonl next to the run traces (data/agent_traces/ locally; override
    with AGENT_GUARDRAIL_LOG_PATH),
  - attached to the run's trace (record["guardrails"]).

Summary of a test session:
    GET /agent/guardrails/summary?session_id=sess-...
    uv run python -m services.agent.harness.observability [--session sess-...] [--log path]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import threading
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from services.agent.tracing import trace_path

FAILURE_TYPES = ("structural", "content", "security")
logger = logging.getLogger("nexova.guardrails")
_lock = threading.Lock()
_SECRETISH = re.compile(r"(eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|bearer\s+\S{12,}|(sk|pk)-[\w-]{12,})", re.I)


def log_path() -> Path:
    """AGENT_GUARDRAIL_LOG_PATH, else next to the run traces (AGENT_TRACE_PATH). In Docker data/ is
    mounted read-only and only AGENT_TRACE_PATH points somewhere writable, so the events follow it."""
    if os.environ.get("AGENT_GUARDRAIL_LOG_PATH"):
        return Path(os.environ["AGENT_GUARDRAIL_LOG_PATH"])
    return trace_path().parent / "guardrails.jsonl"


def _preview(text: str | None) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    text = _SECRETISH.sub("[redacted]", text)          # a log must not become the leak
    return text[:120] + ("..." if len(text) > 120 else "")


def make_event(*, guardrail: str, failure_type: str, action: str, message_preview: str = "",
               detail: str = "", session_id: str | None = None, trace_id: str | None = None,
               client_id: str | None = None) -> dict:
    if failure_type not in FAILURE_TYPES:
        raise ValueError(f"failure_type must be one of {FAILURE_TYPES}, got {failure_type!r}")
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "session_id": session_id, "trace_id": trace_id, "client_id": client_id,
        "guardrail": guardrail, "failure_type": failure_type, "action": action,
        "detail": detail, "message_preview": _preview(message_preview),
    }


def record_events(events: list[dict], *, session_id: str, trace_id: str | None, client_id: str | None,
                  persist: bool = True) -> list[dict]:
    """Stamp, log and (optionally) persist the events one run produced. Never raises on disk errors."""
    stamped = [make_event(**{**{k: e.get(k, "") for k in ("guardrail", "failure_type", "action",
                                                          "message_preview", "detail")},
                             "session_id": session_id, "trace_id": trace_id, "client_id": client_id})
               for e in events]
    for event in stamped:
        logger.warning(json.dumps(event, ensure_ascii=False))
    if persist and stamped:
        try:
            path = log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with _lock, path.open("a", encoding="utf-8") as f:
                for event in stamped:
                    f.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            logger.exception("could not persist guardrail events for %s", trace_id)
    return stamped


def read_events(session_id: str | None = None, path: Path | None = None) -> list[dict]:
    path = path or log_path()
    if not path.exists():
        return []
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [e for e in events if session_id is None or e.get("session_id") == session_id]


def summarize(events: list[dict]) -> dict:
    """Counts per failure type, plus how many were redirects / blocks and per guardrail."""
    by_type = Counter(e["failure_type"] for e in events)
    by_action = Counter(e["action"] for e in events)
    return {
        **{t: by_type.get(t, 0) for t in FAILURE_TYPES},
        "redirects": by_action.get("redirect", 0),
        "blocks": by_action.get("block", 0),
        "total": len(events),
        "by_guardrail": dict(sorted(Counter(e["guardrail"] for e in events).items())),
        "by_action": dict(sorted(by_action.items())),
    }


def session_summary(session_id: str | None = None, path: Path | None = None) -> dict:
    return {"session_id": session_id, **summarize(read_events(session_id, path))}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="How many times each guardrail fired.")
    parser.add_argument("--session", help="only this session_id (default: every session in the log)")
    parser.add_argument("--log", type=Path, help=f"event log (default: {log_path()})")
    args = parser.parse_args(argv)
    print(json.dumps(session_summary(args.session, args.log), indent=2))


if __name__ == "__main__":
    main()
