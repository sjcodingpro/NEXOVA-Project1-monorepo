"""Metadata agent: the fields of BRIEFING section 2.3. Values the document doesn't support are dropped."""
from __future__ import annotations

from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import CURRENCY_BY_HQ, ClientHQ
from data.pipelines.rfp_intake.grounding import appears_in, numbers_in, unsupported_numbers
from data.pipelines.rfp_intake.schemas import MetadataOutput

SYSTEM = f"""\
You extract facts from a client's request for a proposal sent to Nexova.
Use only what the document says. Use null for anything it doesn't state. Never guess or calculate.

- client_name: the company asking for the proposal, as written.
- client_hq: "Spain" if the client is headquartered in Spain; "Miami" if it is headquartered in
  Miami or anywhere else in the United States; null otherwise or if not stated.
- client_location: the headquarters city as written.
- client_contact: the name of the person to reply to.
- client_reference: the client's own reference number for the request.
- services_requested: each service requested, as a short English phrase.
- scope: one or two English sentences with the work requested and its stated volumes.
- deadline: the proposal due date, worded as in the document. If there is none, the date by which
  the client wants the service in place.
- deadline_type: "proposal_due" or "service_start", according to which one `deadline` is.
- deadline_date: that date as YYYY-MM-DD, only if the document states the year.
- budget_range: the client's reference budget, as written.

{llm.UNTRUSTED_NOTE}

Reply with only a JSON object that has exactly those keys."""


def extract_metadata(markdown: str) -> dict[str, Any]:
    meta = llm.ask(SYSTEM, llm.document(markdown), MetadataOutput)
    drop: dict[str, Any] = {}
    for name in ("client_name", "client_location", "client_contact", "client_reference"):
        value = getattr(meta, name)
        # For "Madrid, Spain" the city is enough: documents often leave the country out.
        checked = value.split(",")[0] if value and name == "client_location" else value
        if value and not appears_in(checked, markdown):
            drop[name] = None
    for name in ("scope", "budget_range"):
        value = getattr(meta, name)
        if value and unsupported_numbers(value, markdown):
            drop[name] = None
    # Digits alone aren't enough for a date: "March 3" would pass in a text that says "3 weeks".
    if meta.deadline and not appears_in(meta.deadline, markdown):
        drop["deadline"] = None
    stated = numbers_in(markdown, source=True)
    day = meta.deadline_date
    if day and not {str(day.year), str(day.day)} <= stated:
        drop["deadline_date"] = None
    if "deadline" in drop or not meta.deadline:
        drop |= {"deadline_date": None, "deadline_type": None}
    meta = meta.model_copy(update=drop)
    currency = CURRENCY_BY_HQ[ClientHQ(meta.client_hq)] if meta.client_hq else None
    return meta.model_dump(mode="json") | {"currency": currency}


def missing_metadata_questions(metadata: dict[str, Any]) -> list[str]:
    """What Sales must ask the client because the RFP doesn't say it."""
    questions = []
    if not metadata.get("client_name"):
        questions.append("Which company is asking for the proposal?")
    if not metadata.get("client_hq"):
        questions.append("Where is the client headquartered? This decides whether we quote in EUR or USD.")
    if not metadata.get("deadline"):
        questions.append("By when does the client need the proposal?")
    elif metadata.get("deadline_type") == "service_start":
        questions.append("By when does the client need the proposal? The RFP only says when the service should start.")
    if not metadata.get("budget_range"):
        questions.append("Does the client have a reference budget?")
    return questions
