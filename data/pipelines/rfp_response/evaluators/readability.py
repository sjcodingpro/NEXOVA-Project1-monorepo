"""Readability evaluator: can a client follow the section easily? Needs only the text."""
from __future__ import annotations

import re

# Imported here, not when first used: departments run in threads, and nltk deadlocks if two import it at once.
from nltk.tokenize import sent_tokenize
from readability import Readability
from readability.exceptions import ReadabilityException

from data.pipelines.rfp_intake.metrics import MIN_WORDS, ensure_tokenizer
from data.pipelines.rfp_response.schemas import ReadabilityResult

# Secondary-school level, the usual target for business prose. Real drafts score 7-10 and 8-11.
MAX_GRADE, MAX_FOG = 12.0, 14.0
LONG_SENTENCE_WORDS = 25


def plain_text(markdown: str) -> str:
    """Without Markdown marks. A heading or bullet ends its sentence: otherwise a list would count
    as one huge sentence."""
    lines = []
    for line in markdown.splitlines():
        line = re.sub(r"^\s*(#{1,6}|[-*+]|\d+[.)])\s+", "", line)
        line = re.sub(r"[*_`|]", "", line).strip()
        if line:
            lines.append(line if line[-1] in ".!?" else line.rstrip(":;,") + ".")
    return "\n".join(lines)


def evaluate(draft: str) -> ReadabilityResult:
    ensure_tokenizer()
    text = plain_text(draft)
    try:
        scores = Readability(text)
        grade, fog = round(scores.flesch_kincaid().score, 1), round(scores.gunning_fog().score, 1)
    except ReadabilityException:
        return ReadabilityResult(**{"pass": False}, score=None, details={"note": f"Fewer than {MIN_WORDS} words."},
                                 fixes=[f"The section is too short to evaluate. Write at least {MIN_WORDS} words."])
    details = {"flesch_kincaid_grade": grade, "gunning_fog": fog, "max_grade": MAX_GRADE, "max_fog": MAX_FOG}
    passed = grade <= MAX_GRADE and fog <= MAX_FOG
    fixes = []
    if not passed:
        longest = sorted(sent_tokenize(text), key=lambda s: -len(s.split()))[:3]
        fixes.append(f"Too hard to read (grade {grade}, limit {MAX_GRADE}; fog {fog}, limit {MAX_FOG}). "
                     "Use shorter sentences and simpler words.")
        fixes += [f'Split this sentence: "{" ".join(s.split())}"' for s in longest
                  if len(s.split()) > LONG_SENTENCE_WORDS]
    return ReadabilityResult(**{"pass": passed}, score=grade, details=details, fixes=fixes)
