"""Orchestrator agent: splits the document into one workstream per department the request needs."""
from __future__ import annotations

from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import DEPARTMENTS, department_catalog
from data.pipelines.rfp_intake.convert import split_blocks
from data.pipelines.rfp_intake.schemas import OrchestratorOutput

SYSTEM = f"""\
You split a client's request for a proposal between Nexova's departments:

{department_catalog()}

The document is given as numbered blocks: [B1], [B2]...
Create one workstream for each department whose service the client asks for. Do not add a
department just in case: most requests need only one or two. Hiring the agents of an outsourced
support team is part of `soporte`; use `seleccion` only if the client also wants to recruit people
of its own.
For each workstream list the ids of every block that department needs: its service, volumes, dates
and conditions. A block can go to several departments.
If the client also asks for something no department offers, describe it briefly in
unmapped_requests. Do not invent departments.

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object:
{{"workstreams": [{{"department": "id from the list", "block_ids": ["B1", "B2"]}}],
 "unmapped_requests": ["short English phrase"]}}"""


def plan_workstreams(markdown: str, detected_departments: list[str]) -> dict[str, Any]:
    """Extracts are copied from the document by block id, never written by the model."""
    blocks = split_blocks(markdown)
    numbered = "\n\n".join(f"[{block_id}] {text}" for block_id, text in blocks.items())
    plan = llm.ask(SYSTEM, llm.document(numbered), OrchestratorOutput)

    chosen: dict[str, set[str]] = {}
    unmapped = list(plan.unmapped_requests)
    for stream in plan.workstreams:
        if stream.department in DEPARTMENTS:
            chosen.setdefault(stream.department, set()).update(stream.block_ids)
        else:
            unmapped.append(f"Work assigned to an unknown department: {stream.department}")
    if not chosen:  # the classifier already established that these are needed
        chosen = {department: set() for department in detected_departments}

    workstreams = []
    for department in DEPARTMENTS:
        if department not in chosen:
            continue
        # No valid block ids: give the whole document rather than nothing.
        refs = [b for b in blocks if b in chosen[department]] or list(blocks)
        workstreams.append({"department": department, "section_refs": refs,
                            "prompt_context": "\n\n".join(blocks[b] for b in refs)})
    return {"workstreams": workstreams, "unmapped_requests": unmapped}
