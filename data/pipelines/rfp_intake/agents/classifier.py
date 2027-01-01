"""Classifier agent: is this document a client's request for a Nexova proposal? A hard gate."""
from __future__ import annotations

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import DEPARTMENTS, department_catalog
from data.pipelines.rfp_intake.schemas import ClassifierOutput

SYSTEM = f"""\
You screen documents that reach the Sales team of Nexova, an HR consulting firm.
Decide whether the document is an RFP for Nexova: a prospective CLIENT asking Nexova for a
proposal or price for at least one of these services.

{department_catalog()}

Accept (is_rfp = true):
- formal RFPs with scope, criteria and dates;
- informal requests, such as an email from a company that describes what it needs and asks for a
  proposal. Missing volumes, budget or deadline are not a reason to reject.

Reject (is_rfp = false):
- vendors or partners selling something TO Nexova, even if they mention recruiting or support;
- job applications, newsletters, invoices, contracts and general questions;
- requests for services that are not in the list.

The direction of the sale decides it: who would pay whom?

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object:
{{"is_rfp": true or false, "confidence": 0.0 to 1.0, "reason": "one or two sentences in English",
 "detected_departments": [ids from the list that the client's request needs; [] when rejected]}}"""


def classify(markdown: str) -> ClassifierOutput:
    result = llm.ask(SYSTEM, llm.document(markdown), ClassifierOutput)
    known = [d for d in DEPARTMENTS if d in result.detected_departments]
    if not result.is_rfp:
        return result.model_copy(update={"detected_departments": []})
    if not known:
        # An RFP that needs none of our departments is not an RFP Nexova can answer.
        return result.model_copy(update={
            "is_rfp": False, "detected_departments": [],
            "reason": f"The request does not match any Nexova service. {result.reason}"})
    return result.model_copy(update={"detected_departments": known})
