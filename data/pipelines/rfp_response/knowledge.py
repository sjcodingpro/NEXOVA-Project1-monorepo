"""Nexova's real prices and policies for the generators, from the Milestone 7 knowledge base."""
from __future__ import annotations

import logging

# Used by rag.py, which imports them on first use. Loaded here, before the department threads start.
import openai  # noqa: F401
import qdrant_client  # noqa: F401

from data.pipelines import rag

logger = logging.getLogger("nexova.rfp_response")

QUERIES = {
    "seleccion": ("Executive headhunting standard fee, installments and replacement guarantee",
                  "Hiring process delivery times by profile: executive, managerial, technical",
                  "What the headhunting service line includes"),
    "capacitacion": ("Corporate training program prices by number of weeks and group size",
                     "What the corporate training service line includes and its delivery formats"),
    "soporte": ("Customer support outsourcing monthly fee per agent and minimum contract",
                "What the customer support outsourcing service line includes and minimum team size"),
}
# Advice for salespeople on how to answer a prospect. It doesn't belong in a document the client reads.
INTERNAL_SOURCES = {"objection-handling"}


def company_facts(department: str) -> list[str]:
    """Knowledge-base passages for a department. Empty when it can't be reached: the draft then
    leaves prices to be confirmed instead of guessing them."""
    passages: dict[str, None] = {}
    try:
        for query in QUERIES[department]:
            for hit in rag.retrieve(query, k=3):
                if hit.get("source_document") not in INTERNAL_SOURCES:
                    passages.setdefault(hit["text"].strip())
    except Exception as exc:
        logger.warning("knowledge base unavailable for %s: %s", department, type(exc).__name__)
        return []
    return list(passages)
