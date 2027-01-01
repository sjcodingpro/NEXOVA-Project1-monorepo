"""Who did what, in what order: every node of the three RFP graphs logs one event.

The event goes into the graph's state (`trace`) and, while `recording()` is active, into
rfp_trace_events as it happens. A run that fails halfway is therefore still traceable.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter
from typing import Any, Callable

from langgraph.errors import GraphInterrupt
from sqlmodel import Session

from data.pipelines.rfp_intake.models import TraceEvent, utcnow

logger = logging.getLogger("nexova.rfp_trace")

MAX_TEXT, MAX_ITEMS = 300, 10
_sink: ContextVar[Callable[[dict[str, Any]], None] | None] = ContextVar("rfp_trace_sink", default=None)


def compact(value: Any) -> Any:
    """Small enough to log: long texts are cut, and the full ones stay in their own tables."""
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json", by_alias=True)
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else f"{value[:MAX_TEXT]}… ({len(value)} characters)"
    if isinstance(value, dict):
        return {str(k): compact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        rest = len(value) - MAX_ITEMS
        return [compact(v) for v in value[:MAX_ITEMS]] + ([f"… {rest} more"] if rest > 0 else [])
    return value if value is None or isinstance(value, (bool, int, float)) else str(value)


@contextmanager
def recording(ticket_id: str, engine):
    """Store the events of everything that runs inside, threads included."""
    def store(event: dict[str, Any]) -> None:
        for attempt in (1, 2):  # the second one gets a new connection, if the first was dropped
            try:
                with Session(engine) as session:
                    session.add(TraceEvent(ticket_id=ticket_id, **event))
                    session.commit()
                return
            except Exception:  # losing a log line must not lose a proposal
                if attempt == 2:
                    logger.exception("could not store a trace event of ticket %s", ticket_id)

    token = _sink.set(store)
    try:
        yield
    finally:
        _sink.reset(token)


def traced(agent: str, node: Callable[[Any], dict], reads: tuple[str, ...] = (), department: str | None = None):
    """Wrap a graph node. `reads`: the state keys worth logging as its input."""
    @wraps(node)
    def run(state):
        started, clock = utcnow(), perf_counter()
        given = {k: compact(state[k]) for k in reads if state.get(k) is not None}

        def log(outcome: str, output: dict[str, Any]) -> dict[str, Any]:
            event = {"ts": started, "duration_ms": round((perf_counter() - clock) * 1000), "agent": agent,
                     "department": department, "outcome": outcome, "input": given, "output": compact(output)}
            if (store := _sink.get()) is not None:
                store(event)
            return event | {"ts": started.isoformat()}

        try:
            result = node(state)
        except GraphInterrupt as pause:
            log("paused", {"waiting_for": [i.value for i in pause.args[0]] if pause.args else []})
            raise
        except Exception as exc:
            log("failed", {"error": type(exc).__name__})
            raise
        return {**result, "trace": [log("ok", {k: v for k, v in result.items() if k != "trace"})]}
    return run
