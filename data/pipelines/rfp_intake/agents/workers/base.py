"""What the department workers share: the prompt, and the checks applied to every reply."""
from __future__ import annotations

import json
from typing import Any

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import Department
from data.pipelines.rfp_intake.grounding import fold, unsupported_numbers
from data.pipelines.rfp_intake.schemas import WorkerOutput, WorkerReply

# Metadata a worker may see. `scope` and `services_requested` describe the other departments'
# work too, so they stay out.
SHARED_METADATA = ("client_name", "client_hq", "client_location", "currency", "deadline", "deadline_type",
                   "budget_range")


def system_prompt(department: Department, focus: str) -> str:
    figures = "\n".join(f'- "{f.key}": {f.description}' for f in department.figures)
    return f"""\
You are the analyst of Nexova's {department.name} department. You read the parts of a client's
request that concern your department, so that {department.owner} can prepare their part of the proposal:
{department.contributes}.

{focus}

Rules:
- Use only the metadata and the extract below. Never add a number, date, name or condition that is
  not there, and don't estimate one. What is missing goes in open_questions.
- open_questions: each question once. "about" is the key of the figure it asks about, or "other".
- Other departments handle the rest of the request. Don't ask about their services.
- Do not commit Nexova to anything: you describe what the client asked for.
- Write in English, in short sentences someone can act on.

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object:
{{"key_aspects": ["what the client needs from this department"],
 "figures": {{"key": "value as stated in the extract, or null"}},
 "open_questions": [{{"about": "figure key or other", "question": "what must be asked before quoting"}}]}}

"figures" must have exactly these keys:
{figures}"""


def _unique(items: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    for item in items:
        if item.strip():
            seen.setdefault(fold(item), item.strip())
    return list(seen.values())


def analyse(department: Department, focus: str, metadata: dict[str, Any], extract: str) -> WorkerOutput:
    shared = {k: metadata.get(k) for k in SHARED_METADATA}
    context = json.dumps(shared, ensure_ascii=False, indent=1)
    # The metadata also comes from the client's document, so it goes inside the wrapper.
    user = llm.document(f"METADATA\n{context}\n\nEXTRACT\n{extract}")
    reply = llm.ask(system_prompt(department, focus), user, WorkerReply)

    source = f"{context}\n{extract}"
    questions = []
    aspects = []
    for aspect in reply.key_aspects:
        if unsupported_numbers(aspect, source):
            questions.append("The analysis produced a figure that is not in the RFP, and it was removed. "
                             "Check the department's extract of the RFP.")
        else:
            aspects.append(aspect)

    figures: dict[str, str | None] = {}
    for figure in department.figures:
        value = reply.figures.get(figure.key)
        if value and unsupported_numbers(value, source):
            value = None
        figures[figure.key] = value
        if value is None:
            questions.append(figure.question)
    # A missing figure already has its standard question above: skip the model's version of it.
    missing = {key for key, value in figures.items() if value is None}
    questions += [q.question for q in reply.open_questions
                  if q.about not in missing and not unsupported_numbers(q.question, source)]

    if not aspects:
        raise llm.ModelReplyError(f"{department.id}: no key aspect is supported by the RFP.")
    return WorkerOutput(department=department.id, key_aspects=_unique(aspects), figures=figures,
                        open_questions=_unique(questions), suggested_contact_role=department.contact)
