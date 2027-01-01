"""Synthesizer agent: one summary for Sales of what each department needs and who to ask."""
from __future__ import annotations

import json
from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.agents.metadata import missing_metadata_questions
from data.pipelines.rfp_intake.briefing import DEPARTMENTS, ROUTING_NEXT
from data.pipelines.rfp_intake.grounding import unsupported_numbers
from data.pipelines.rfp_intake.schemas import SynthesizerReply

SYSTEM = f"""\
You consolidate the analyses of several Nexova departments about one client request, for the Sales
team. They must understand the request without opening the original document.

- summary: two or three English sentences: who the client is, what they want, and the key date.
- by_department: for each department in the input, and no other, what that department must deliver
  so Sales can write the proposal: its contribution (`must_contribute`), made specific to this
  request with its key aspects. Start each with a verb, e.g. "Estimate the time-to-close for the 3
  analyst roles". These are deliverables from Nexova's own team, not questions for the client: what the RFP leaves out is
  already listed elsewhere.
- contradictions: places where two departments state incompatible facts about the same thing. Say
  what each one states. Do not choose between them. [] if there are none.

Use only the input. Never add a number, date or condition that is not there.

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object:
{{"summary": "...", "by_department": [{{"department": "id", "needs": ["..."]}}], "contradictions": []}}"""

_SUMMARY_METADATA = ("client_name", "client_hq", "client_location", "services_requested", "scope", "deadline",
                     "deadline_type", "budget_range", "currency")


def _fallback_summary(metadata: dict[str, Any], departments: list[str]) -> str:
    """Plain facts, used when the model's summary contains a figure the analyses don't."""
    names = ", ".join(DEPARTMENTS[d].name for d in departments)
    deadline = f" Deadline: {metadata['deadline']}." if metadata.get("deadline") else ""
    return f"RFP from {metadata.get('client_name') or 'an unnamed client'}. Departments involved: {names}.{deadline}"


def synthesize(metadata: dict[str, Any], analyses: list[dict[str, Any]], unmapped_requests: list[str],
               readability: dict[str, Any]) -> dict[str, Any]:
    """Contacts, open questions and departments are copied by code. The model only words the rest."""
    order = list(DEPARTMENTS)
    analyses = sorted(analyses, key=lambda a: order.index(a["department"]))
    departments = [a["department"] for a in analyses]
    source = json.dumps({"metadata": {k: metadata.get(k) for k in _SUMMARY_METADATA},
                         "departments": [{"must_contribute": DEPARTMENTS[a["department"]].contributes}
                                         | {"department": a["department"], "key_aspects": a["key_aspects"],
                                            "figures": {k: v for k, v in a["figures"].items() if v}}
                                         for a in analyses]},
                        ensure_ascii=False, indent=1)
    reply = llm.ask(SYSTEM, llm.document(source), SynthesizerReply)

    def grounded(items: list[str]) -> list[str]:
        return [i.strip() for i in items if i.strip() and not unsupported_numbers(i, source)]

    needs = {d.department: grounded(d.needs) for d in reply.by_department}
    return {
        "summary": (_fallback_summary(metadata, departments) if unsupported_numbers(reply.summary, source)
                    else reply.summary.strip()),
        "by_department": [{
            "department": a["department"],
            "needs": needs.get(a["department"]) or a["key_aspects"],
            "open_questions": a["open_questions"],
            "contact": a["suggested_contact_role"],
        } for a in analyses],
        "client_questions": missing_metadata_questions(metadata),
        "contradictions": grounded(reply.contradictions),
        "unmapped_requests": unmapped_requests,
        "readability_estimate": readability.get("complexity"),
        "routing_next": ROUTING_NEXT,
    }
