"""Runs the support agent as it is, and hands out its answer while the model writes it.

The graph, its nodes and its tools don't change: run_agent() gets a graph whose invoke() streams. The `custom`
stream mode carries the model's tokens (the nodes call the model directly, not through LangChain, so the
`messages` mode would stay silent) and the `values` mode carries the state after each node.

What the model writes is not what the customer may read yet:
- it writes JSON ({"reply": ..., "memory_proposal": ...}), so only the reply is taken out of it;
- output_guard checks the finished answer, which is too late here. The same checks run on the text so far, and
  the last HOLD_BACK_CHARS are kept back: a forbidden phrase is found before its first word is shown.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from typing import Any, Callable

from langgraph.config import get_stream_writer

from data.pipelines import rag
from services.agent import nodes
from services.agent.graph import GRAPH, run_agent
from services.agent.harness.output_guards import SHINGLE_WORDS, validate_output
from services.agent.harness.policy import SupportSession

# The longest phrase that output_guards looks for (commercial terms: two words up to 60 characters apart).
HOLD_BACK_CHARS = 100
HOLD_BACK_WORDS = SHINGLE_WORDS + 2

_REPLY_START = re.compile(r'"reply"\s*:\s*"')
_REPLY_BODY = re.compile(r'(?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*')
_WORD = re.compile(r"\s*\S+\s*")


class Stopped(BaseException):
    """The customer interrupted. Not an Exception: the nodes turn those into a "generation failed" answer."""


@dataclass
class StreamedAnswer:
    answer: str | None
    error: str | None
    trace_id: str


def reply_so_far(raw: str) -> str:
    """The reply inside the model's unfinished output."""
    text = raw.lstrip()
    if not text.startswith(("{", "`")):
        return text  # a casual answer, or a model that ignored the JSON format
    start = _REPLY_START.search(text)
    if not start:
        return ""
    body = _REPLY_BODY.match(text, start.end()).group(0)
    body = re.sub(r"\\u[dD][89abAB][0-9a-fA-F]{2}$", "", body)  # half of an emoji
    return json.loads(f'"{body}"', strict=False).lstrip()


class GuardedText:
    """Releases an answer in order, never further than what the output guard has accepted."""

    def __init__(self, session: SupportSession, on_text: Callable[[str], None]):
        self.session, self.on_text = session, on_text
        self.released = ""
        self.held = False  # the guard objected: only the final answer can say what may be shown

    def update(self, text: str) -> None:
        if self.held or not text.startswith(self.released):
            return
        words = list(re.finditer(r"\S+", text))
        if len(words) <= HOLD_BACK_WORDS:
            return
        # Whole words only, so that a long token or key is never shown in part.
        limit = min(words[-HOLD_BACK_WORDS].start(), len(text) - HOLD_BACK_CHARS)
        cut = max((w.start() for w in words if w.start() <= limit), default=0)
        if cut <= len(self.released):
            return
        if validate_output(text, self.session).action != "pass":
            self.held = True
            return
        self._release(text[:cut])

    def finish(self, answer: str) -> None:
        """`answer` has been through output_guard. If it isn't what was being shown, the caller replaces it."""
        if answer.startswith(self.released):
            self._release(answer)

    def _release(self, text: str) -> None:
        for word in _WORD.findall(text[len(self.released):]):
            self.on_text(word)
        self.released = text


class _StreamingGraph:
    """GRAPH for run_agent(), except that invoke() shows its progress and can be stopped."""

    def __init__(self, text: GuardedText, stop: threading.Event):
        self.text, self.stop = text, stop

    def __getattr__(self, name: str) -> Any:
        return getattr(GRAPH, name)

    def _on_token(self, token: str) -> None:
        if self.stop.is_set():
            raise Stopped
        if token:
            get_stream_writer()(token)

    def invoke(self, inputs: dict, config: dict) -> dict:
        state, raw, lead = {}, "", ""
        with rag.streaming(self._on_token):
            for mode, chunk in GRAPH.stream(inputs, config, stream_mode=["custom", "values"]):
                if self.stop.is_set():
                    raise Stopped
                if mode == "custom":
                    raw += chunk
                    self.text.update(lead + reply_so_far(raw))
                else:
                    state = chunk
                    lead = _ticket_part(state)
        return state


def _ticket_part(state: dict) -> str:
    """A question about a ticket and a policy is answered with the ticket first (nodes.synthesize_answer)."""
    if state.get("route") != "both" or not state.get("tool_result"):
        return ""
    if state["tool_result"].get("found"):
        return nodes._ticket_text(state["tool_result"]) + "\n\n"
    return f"{state['tool_fallback']}\n\n" if state.get("tool_fallback") else ""


def stream_agent(question: str, session: SupportSession, on_text: Callable[[str], None],
                 stop: threading.Event) -> StreamedAnswer | None:
    """Blocking: run it in a thread. `on_text` gets the answer piece by piece. None if `stop` was set."""
    text = GuardedText(session, on_text)
    try:
        record = run_agent(question, session=session, graph=_StreamingGraph(text, stop))
    except Stopped:
        return None
    if stop.is_set():
        return None
    error = record["error"] or (None if record["answer"] else "agent_failed")
    if not error:
        text.finish(record["answer"])
    return StreamedAnswer(record["answer"], error, record["trace_id"])
