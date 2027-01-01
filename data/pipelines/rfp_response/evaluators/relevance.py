"""Relevance evaluator: does the section answer what the client asked this department for?"""
from __future__ import annotations

import re
from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_response.generators import FORMATS
from data.pipelines.rfp_response.schemas import RelevanceReply, RelevanceResult

SYSTEM = f"""\
You check whether a section of a pricing proposal answers what the client asked for. You get a
numbered list of points and the section.

A point is not answered only if the section ignores it, contradicts it, or answers something else.
It counts as answered if the section deals with it in other words, or says openly that it is to be
confirmed. It also counts as answered if the section offers something different from what was asked
(later, smaller, or subject to agreement) and says so: whether the offer is good enough is not your
decision. One suitable option is enough: the section doesn't have to list alternatives, nor to repeat a
fact it already uses. Do not judge style, price, policy or level of detail.

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object, with one entry for every point. First say in a few English words
where the section deals with it, or what is absent; then decide:
{{"points": [{{"id": "P1", "why": "...", "answered": true}}]}}"""


def points_to_answer(department: str, workstream: dict[str, Any]) -> list[str]:
    """What the client asked for, plus what BRIEFING section 2.1 says the department contributes."""
    figures = {f.key: f.description for f in DEPARTMENTS[department].figures}
    stated = [f"{figures[k]}: {v}" for k, v in (workstream.get("figures") or {}).items() if v and k in figures]
    agreed = [f"Change that had to be made: {c}" for c in (workstream.get("agreed_changes") or [])[-1:]]
    return [*agreed, *workstream["key_aspects"], *stated, *DEPARTMENTS[department].contributes.split(", ")]


def missing_headings(department: str, draft: str) -> list[str]:
    present = {h.strip().lower() for h in re.findall(r"^#{2,4}\s+(.+?)\s*#*$", draft, re.M)}
    return [h for h in FORMATS[department].headings if h.lower() not in present]


def evaluate(department: str, draft: str, workstream: dict[str, Any]) -> RelevanceResult:
    points = {f"P{i}": p for i, p in enumerate(points_to_answer(department, workstream), start=1)}
    listed = "\n".join(f"{k}. {p}" for k, p in points.items())

    def every_point(reply: RelevanceReply) -> None:
        unjudged = points.keys() - {p.id for p in reply.points}
        if unjudged:
            raise ValueError(f"no verdict for {', '.join(sorted(unjudged))}")

    reply = llm.ask(SYSTEM, llm.document(f"POINTS\n{listed}\n\nSECTION\n{draft}"), RelevanceReply, every_point)
    missing = [f'The heading "{h}" is missing' for h in missing_headings(department, draft)]
    missing += [f"{points[p.id]} ({p.why.rstrip('.')})" for p in reply.points if not p.answered and p.id in points]
    return RelevanceResult(**{"pass": not missing}, missing_aspects=missing)
