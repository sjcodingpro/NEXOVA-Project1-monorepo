"""A scripted model for the RFP tests: each agent is recognised by its system prompt."""
import json
import re
from pathlib import Path

from data.pipelines.rfp_intake import convert, llm
from data.pipelines.rfp_intake.agents import classifier, metadata, orchestrator, synthesizer
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_response.evaluators import guidelines, relevance

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "rfp" / "rfp-requests" / "nexova"


def sample(number: int) -> Path:
    return SAMPLES / f"nexova-request-{number}.pdf"


def markdown(number: int) -> str:
    return convert.pdf_to_markdown(sample(number))


def agent_of(system: str) -> str:
    for name, module in (("classifier", classifier), ("metadata", metadata), ("orchestrator", orchestrator),
                         ("synthesizer", synthesizer)):
        if system == module.SYSTEM:
            return name
    if system == relevance.SYSTEM:
        return "relevance"
    if system == guidelines.NAMES_SYSTEM:
        return "client_names"
    for department in DEPARTMENTS.values():
        if system.startswith(f"You write the {department.name} section"):
            return f"write_{department.id}"
    for department, owner in (("seleccion", "Javier Almeida"), ("capacitacion", "Elena Vargas"),
                              ("soporte", "Roberto Díaz")):
        if owner in system:
            return department
    raise AssertionError("unknown agent prompt")


class ScriptedModel:
    """Replies per agent. A list is consumed one reply per call; anything else repeats.
    A function gets the user prompt."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.calls: list[tuple[str, str]] = []

    def __call__(self, system: str, user: str) -> str:
        agent = agent_of(system)
        self.calls.append((agent, user))
        reply = self.replies[agent]
        if isinstance(reply, list):
            reply = reply.pop(0)
        if callable(reply):
            reply = reply(user)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    def agents_called(self) -> list[str]:
        return [agent for agent, _ in self.calls]

    def prompt_for(self, agent: str) -> str:
        return self.prompts_for(agent)[0]

    def prompts_for(self, agent: str) -> list[str]:
        return [user for name, user in self.calls if name == agent]


def install(monkeypatch, replies: dict) -> ScriptedModel:
    model = ScriptedModel(replies)
    monkeypatch.setattr(llm, "_call_model", model)
    return model


VANTEX = {
    "classifier": {"is_rfp": True, "confidence": 0.97, "reason": "Formal RFP with scope, criteria and due date.",
                   "detected_departments": ["capacitacion", "seleccion"]},
    "metadata": {"client_name": "Vantex Retail Group, S.A.", "client_hq": "Spain", "client_location": "Madrid",
                 "client_contact": "Ricardo Núñez", "client_reference": "VRG-2026-011",
                 "services_requested": ["Executive search", "Leadership training"],
                 "scope": "Executive search for 5 mid-management roles and leadership training for 40 participants.",
                 "deadline": "August 18, 2026", "deadline_date": "2026-08-18", "deadline_type": "proposal_due",
                 "budget_range": None},
    "orchestrator": {"workstreams": [{"department": "seleccion", "block_ids": ["B8", "B10", "B12"]},
                                     {"department": "capacitacion", "block_ids": ["B8", "B11"]}],
                     "unmapped_requests": []},
    "seleccion": {"key_aspects": ["Fill 5 mid-management positions", "First shortlist within 3 weeks of signing"],
                  "figures": {"roles": "5 mid-management positions", "time_to_close": "Shortlist in 3 weeks",
                              "role_requirements": None},
                  "open_questions": ["Which other roles are included?"]},
    "capacitacion": {"key_aspects": ["Leadership program for 40 participants"],
                     "figures": {"program": "Leadership", "participants": "40", "duration": "Quarterly",
                                 "delivery_format": None}, "open_questions": []},
    "synthesizer": {"summary": "Vantex Retail Group wants 5 managers and leadership training by August 18, 2026.",
                    "by_department": [{"department": "seleccion", "needs": ["Confirm a search plan for 5 roles"]},
                                      {"department": "capacitacion", "needs": ["Propose a program for 40 people"]}],
                    "contradictions": []},
}

NUBESOFT = {
    "classifier": {"is_rfp": True, "confidence": 0.9, "reason": "A company asks for a proposal for a support team.",
                   "detected_departments": ["soporte"]},
    "metadata": {"client_name": "NubeSoft", "client_hq": "Miami", "client_location": "Miami",
                 "client_contact": "Derek Coleman", "client_reference": None,
                 "services_requested": ["Outsourced customer support"],
                 "scope": "12 support agents with 24/7 coverage.", "deadline": "August 23rd",
                 "deadline_date": "2026-08-23",  # the email never states a year: must be dropped
                 "deadline_type": "service_start", "budget_range": None},
    "orchestrator": {"workstreams": [{"department": "soporte", "block_ids": ["B4", "B5", "B6"]}],
                     "unmapped_requests": []},
    "soporte": {"key_aspects": ["12 support agents covering 24/7"],
                "figures": {"agents": "12", "shifts": "24/7", "response_sla": None, "volume": None,
                            "start_date": "August 23rd"}, "open_questions": []},
    "synthesizer": {"summary": "NubeSoft needs 12 support agents, 24/7, by August 23rd.",
                    "by_department": [{"department": "soporte", "needs": ["Confirm staffing for 12 agents"]}],
                    "contradictions": []},
}

VENDOR = {"classifier": {"is_rfp": False, "confidence": 0.98, "reason": "A vendor is selling an ATS to Nexova.",
                         "detected_departments": ["seleccion"]}}


# --- Part 2 -------------------------------------------------------------------------------------
FACTS = {
    "seleccion": ["Executive headhunting: fee of 22% of the gross annual salary, billed 30% / 30% / 40%. Free "
                  "replacement within 6 months.", "Managerial profiles take 6 weeks on average."],
    "capacitacion": ["Programs of 4, 8 and 12 weeks for groups of up to 15 people: 3,500, 6,200 and 8,900 USD. "
                     "Larger groups need a custom quote."],
    "soporte": ["Monthly fee per agent between 1,800 and 2,400 USD. Minimum contract: 6 months."],
}

DRAFTS = {
    "seleccion": """## Talent Selection

### Roles to fill
- We will fill 5 mid-management positions in your stores and regions.
- The exact titles are to be confirmed with your team.

### Process and estimated time-to-close
- We search the market directly, test the skills of each person and check their references.
- Estimated time-to-close: 30 business days. This is an average, not a promise.
- You asked for a shortlist in 3 weeks. An earlier date must be agreed with us first.

### Consulting hours
- The hours are to be confirmed after the first meeting.

### Pricing
- The fee is 22% of the gross annual salary of each role, in EUR.
- We bill 30% at the start, 30% with the final shortlist and 40% when the person is hired.

### Guarantee
- Nexova's standard 90-day satisfaction guarantee is included.

### To be confirmed
- The titles of the 5 roles and the salary of each one.
""",
    "capacitacion": """## Corporate Training

### Training program
- We propose a leadership program for the 40 people in your group.
- The program helps your managers lead their teams and plan their work.

### Duration and delivery format
- The program lasts 12 weeks. This is the option closest to the quarter you asked for.
- You can choose classes in person, online or a mix of both. Please tell us which one you prefer.

### Pricing
- Your group is larger than 15 people, so it needs a custom quote.
- The amount in EUR is to be confirmed.

### Guarantee
- Nexova's standard 90-day satisfaction guarantee is included.

### To be confirmed
- The format of the classes, the dates and the final price for the group.
""",
    "soporte": """## Customer Support Outsourcing

### Agent staffing
- We will provide 12 agents who work only for your company.
- Nexova hires, trains and manages the whole team for you.

### Shifts and coverage
- The team covers 24/7. We will agree the shifts with you before the start on August 23rd.

### Response SLA
- Nexova commits to a 24-hour response SLA for every contact.

### Pricing
- The monthly fee is between 1,800 and 2,400 USD per agent.
- For 12 agents, the monthly fee is between 21,600 and 28,800 USD.
- The minimum contract is 6 months.

### Guarantee
- Nexova's standard 90-day satisfaction guarantee is included.

### To be confirmed
- The number of contacts per month, the languages and the channels you need.
""",
}

def verdicts(prompt: str, missing: dict[str, str] | None = None) -> dict:
    """A relevance reply that judges every point of the prompt. `missing`: id -> reason."""
    missing = missing or {}
    ids = re.findall(r"^(P\d+)\. ", prompt, re.M)
    return {"points": [{"id": i, "why": missing.get(i, "stated"), "answered": i not in missing} for i in ids]}


RESPONSE = {**{f"write_{d}": text for d, text in DRAFTS.items()},
            "relevance": lambda user: verdicts(user), "client_names": {"client_references": []}}


def install_facts(monkeypatch) -> None:
    from data.pipelines.rfp_response import knowledge

    monkeypatch.setattr(knowledge, "company_facts", lambda department: FACTS[department])


def section_input(department: str) -> tuple[dict, dict]:
    """(metadata, workstream) as Part 1 hands them over."""
    source, currency = (NUBESOFT, "USD") if department == "soporte" else (VANTEX, "EUR")
    return ({**source["metadata"], "currency": currency},
            {"department": department, "extract": "", **source[department]})


# --- Part 3 -------------------------------------------------------------------------------------
def training_that(line: str) -> str:
    return DRAFTS["capacitacion"].replace("### Pricing", f"- Training {line}\n\n### Pricing")


SEQUENCED_TRAINING = training_that("starts after the selection process closes.")
# As the arbitration asks for it. In a first draft the figure would have no source, and Part 2 would refuse it.
SEQUENCED_30 = training_that("starts after the selection process closes, no earlier than 30 business days after signing.")
OWNERS = {"seleccion": "Javier Almeida", "capacitacion": "Elena Vargas", "soporte": "Roberto Díaz"}


def drafted(engine, monkeypatch, number: int, **replies) -> tuple[str, ScriptedModel]:
    """A ticket after Parts 1 and 2, with its approvals just opened: (ticket id, scripted model)."""
    from sqlmodel import Session

    from data.pipelines.rfp_intake import service as intake
    from data.pipelines.rfp_produce import service as produce
    from data.pipelines.rfp_response import service as response

    model = install(monkeypatch, {**(VANTEX if number == 1 else NUBESOFT), **RESPONSE,
                                  "write_capacitacion": SEQUENCED_TRAINING, **replies})
    with Session(engine) as session:
        ticket_id = intake.create_ticket(session, sample(number).read_bytes(), sample(number).name, "1").ticket_id
    intake.run_intake(ticket_id, engine)
    with Session(engine) as session:
        response.claim(session, ticket_id)
    response.run_response(ticket_id, engine)
    with Session(engine) as session:
        produce.open_approvals(session, ticket_id)
    return ticket_id, model


def work(engine, ticket_id: str, *departments: str) -> None:
    """Run the background jobs, and the ones they ask for, until only people are awaited."""
    from sqlmodel import Session

    from data.pipelines.rfp_produce import service as produce

    if departments:
        todo = list(departments)
    else:
        with Session(engine) as session:
            todo = produce.unfinished(session, ticket_id)
    while todo:
        todo += produce.advance(ticket_id, todo.pop(0), engine, job_id="test")


def answer(engine, ticket_id: str, department: str, decision: str = "approve", reason: str | None = None,
           revision: int | None = None) -> None:
    """What the API does when an owner decides. Nothing runs yet."""
    from sqlmodel import Session

    from data.pipelines.rfp_intake import service as intake
    from data.pipelines.rfp_produce import service as produce

    with Session(engine) as session:
        if revision is None:
            _, _, sections = intake.get_ticket(session, ticket_id)
            revision = next(s.revisions for s in sections if s.department_id == department)
        produce.decide(session, ticket_id, department, revision, decision, OWNERS[department],
                       comment=reason if decision == "reject" else None,
                       requested_changes=reason if decision == "request_changes" else None)
