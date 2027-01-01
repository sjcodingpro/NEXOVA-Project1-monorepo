"""Business facts from docs/rfp/nexova-BRIEFING.md. The only place they are written in code."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TicketStatus(StrEnum):
    """BRIEFING section 2.3."""
    ANALYZING = "analyzing"
    DISCARDED = "discarded"
    INTAKE_COMPLETE = "intake_complete"
    DRAFTING = "drafting"
    UNDER_EVALUATION = "under_evaluation"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    DONE = "done"


class ClientHQ(StrEnum):
    SPAIN = "Spain"
    MIAMI = "Miami"  # also covers clients headquartered elsewhere in the US (BRIEFING section 5)


CURRENCY_BY_HQ = {ClientHQ.SPAIN: "EUR", ClientHQ.MIAMI: "USD"}

# ticket.routing_next: which part of the workflow takes the ticket next.
ROUTING_NEXT = "proposal_generation_queue"  # Part 1 -> Part 2
APPROVAL_QUEUE = "approval_queue"  # Part 2 -> Part 3
APPROVALS_RUNNING = "approval_processing"  # Part 3: a background job has work to do
OWNER_DECISION = "department_owners"  # Part 3: only people are awaited

SALES_DIRECTOR = "Marcos Ibáñez"


@dataclass(frozen=True)
class Figure:
    """Something a department needs in order to quote. Missing from the RFP -> `question` is asked."""
    key: str
    description: str
    question: str


@dataclass(frozen=True)
class Department:
    id: str
    name: str
    owner: str
    service: str
    contributes: str
    figures: tuple[Figure, ...]

    @property
    def contact(self) -> str:
        return f"{self.name} — {self.owner}"


DEPARTMENTS: dict[str, Department] = {d.id: d for d in (
    Department(
        id="seleccion", name="Talent Selection Operations", owner="Javier Almeida",
        service="headhunting: search and selection of executive or mid-management profiles",
        contributes="roles to fill, estimated time-to-close, consulting hours needed",
        figures=(
            Figure("roles", "how many roles must be filled, and which ones",
                   "How many roles must be filled, and which ones?"),
            Figure("time_to_close", "the hiring or shortlist timeline the client expects",
                   "By when does the client need the roles filled?"),
            Figure("role_requirements", "seniority, location or experience required for the roles",
                   "What seniority, location and experience do the roles require?"),
        )),
    Department(
        id="capacitacion", name="Corporate Training", owner="Elena Vargas",
        service="corporate training: soft-skills and leadership programs",
        contributes="applicable training programs, duration, delivery format",
        figures=(
            Figure("program", "the training topic or program requested",
                   "Which training program or topic does the client want?"),
            Figure("participants", "the number of training participants",
                   "How many people will take the training?"),
            Figure("duration", "the program's duration or frequency",
                   "How long should the training run?"),
            Figure("delivery_format", "whether delivery is in person, online or hybrid",
                   "Should the training be in person, online or hybrid?"),
        )),
    Department(
        id="soporte", name="Customer Support (outsourcing)", owner="Roberto Díaz",
        service="outsourced customer-support teams",
        contributes="agent staffing, shifts, committed response SLA",
        figures=(
            Figure("agents", "the number of support agents requested",
                   "How many support agents does the client need?"),
            Figure("shifts", "the coverage hours or shifts requested",
                   "Which coverage hours or shifts are needed?"),
            Figure("response_sla", "the response time the client requires from the support team",
                   "What response time does the client expect from the support team?"),
            Figure("volume", "the ticket or contact volume the team must handle",
                   "How many tickets or contacts per month should the team expect?"),
            Figure("start_date", "when the support team must be in place",
                   "When must the support team be in place?"),
        )),
)}


def department_catalog() -> str:
    """The department list as prompt text."""
    return "\n".join(f"- {d.id}: {d.name}. Service: {d.service}." for d in DEPARTMENTS.values())
