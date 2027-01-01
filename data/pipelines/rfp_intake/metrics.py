"""Readability of the converted Markdown, used to anticipate processing cost (not as a grade)."""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("nexova.rfp_intake")

MIN_WORDS = 100  # py-readability-metrics refuses shorter texts
# Rough cost bands from length and Gunning Fog. A planning hint for Sales, nothing depends on them.
HIGH_WORDS, HIGH_FOG = 2000, 17
MEDIUM_WORDS, MEDIUM_FOG = 600, 12


def _ensure_tokenizer() -> None:
    import nltk

    try:
        nltk.data.find("tokenizers/punkt_tab")
    except LookupError:
        nltk.download("punkt_tab", quiet=True)


def _complexity(words: int, fog: float | None) -> str:
    fog = fog or 0
    if words >= HIGH_WORDS or fog >= HIGH_FOG:
        return "high"
    return "medium" if words >= MEDIUM_WORDS or fog >= MEDIUM_FOG else "low"


def readability_metrics(markdown: str) -> dict[str, Any]:
    """Scores are None, with the reason in `note`, when the library can't compute them."""
    words = len(re.findall(r"\w+", markdown))
    result: dict[str, Any] = {
        "word_count": words,
        "estimated_tokens": round(len(markdown) / 4),
        "flesch_kincaid_grade": None, "gunning_fog": None, "flesch_reading_ease": None, "note": None,
    }
    try:
        _ensure_tokenizer()
        from readability import Readability

        r = Readability(markdown)
        result["flesch_kincaid_grade"] = round(r.flesch_kincaid().score, 1)
        result["gunning_fog"] = round(r.gunning_fog().score, 1)
        result["flesch_reading_ease"] = round(r.flesch().score, 1)
    except Exception as exc:  # metrics are a hint: they never stop an intake
        logger.warning("readability metrics unavailable: %s", type(exc).__name__)
        result["note"] = (f"Fewer than {MIN_WORDS} words: readability scores are not reliable."
                          if words < MIN_WORDS else "Readability scores could not be computed.")
    result["complexity"] = _complexity(words, result["gunning_fog"])
    return result
