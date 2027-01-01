"""What a draft commits Nexova to, as data. The arbitration compares these values, not the prose."""
from __future__ import annotations

import re
from typing import Any

from data.pipelines.rfp_response.evaluators.guidelines import (CURRENCY_PATTERNS, SUPPORT_SLA_HOURS, business_days,
                                                               closing_times, plain_typography, sentences,
                                                               support_sla)

_START = re.compile(r"\b(start|begin|commence|kick[\s-]?off)\w*\b", re.I)
_AFTER_SELECTION = re.compile(r"\b(after|once|following|when)\b.*\b(selection|search|hir(e|ed|ing)|recruit\w*|roles?|"
                              r"positions?)\b", re.I)
_LENGTH = re.compile(r"\b(lasts?|runs?|takes?|duration)\b", re.I)
_AGENTS = re.compile(r"\b(\d+)\s+(?:[a-z-]+\s+){0,3}agents?\b", re.I)


def _training_start(text: str) -> tuple[bool, float | None]:
    """(does it wait for the selection?, earliest start in business days from the signature)."""
    waits, days = False, []
    for sentence in sentences(text):
        start = _START.search(sentence)
        if not start:
            continue
        waits = waits or bool(_AFTER_SELECTION.search(sentence))
        days += business_days(_LENGTH.split(sentence[start.end():])[0])
    return waits, min(days) if days else None


def extract(department: str, draft: str) -> dict[str, Any]:
    text = plain_typography(draft)
    found: dict[str, Any] = {"currencies": [c for c, pattern in CURRENCY_PATTERNS.items() if pattern.search(text)]}
    agents = _AGENTS.search(text)
    if department == "seleccion":
        closing = [days for days, _ in closing_times(text)]
        found["shortest_close_days"] = min(closing) if closing else None
        found["last_close_days"] = max(closing) if closing else None
        found["support_agents"] = int(agents[1]) if agents else None
    elif department == "capacitacion":
        found["starts_after_selection"], found["training_start_days"] = _training_start(text)
    elif department == "soporte":
        found["response_sla_hours"] = SUPPORT_SLA_HOURS if support_sla(text, None) is None else None
        found["support_agents"] = int(agents[1]) if agents else None
    return found
