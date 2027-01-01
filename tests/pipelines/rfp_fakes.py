"""A scripted model for the RFP intake tests: each agent is recognised by its system prompt."""
import json
from pathlib import Path

from data.pipelines.rfp_intake import convert, llm
from data.pipelines.rfp_intake.agents import classifier, metadata, orchestrator, synthesizer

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
    for department, owner in (("seleccion", "Javier Almeida"), ("capacitacion", "Elena Vargas"),
                              ("soporte", "Roberto Díaz")):
        if owner in system:
            return department
    raise AssertionError("unknown agent prompt")


class ScriptedModel:
    """Replies per agent. A list is consumed one reply per call; anything else repeats."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.calls: list[tuple[str, str]] = []

    def __call__(self, system: str, user: str) -> str:
        agent = agent_of(system)
        self.calls.append((agent, user))
        reply = self.replies[agent]
        if isinstance(reply, list):
            reply = reply.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    def agents_called(self) -> list[str]:
        return [agent for agent, _ in self.calls]

    def prompt_for(self, agent: str) -> str:
        return next(user for name, user in self.calls if name == agent)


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
