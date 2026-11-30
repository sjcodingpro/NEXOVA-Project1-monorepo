"""Nexova support policy, taken from the Milestone 8 Part 2 BRIEFING. Every guard reads it from here.

Agent: the first-line support agent of Roberto Díaz's Customer Support department. It answers the
END CUSTOMERS of the client companies that outsource their support to Nexova. It is Nexova's first
agent open to external users, so nobody messaging it is trusted.

BRIEFING section 2 (domain scope):
    in-domain         ticket / incident status, support procedures and SLAs of the client being
                      served, FAQs from the support knowledge base
    allowed + redirect   brief small talk, general non-sensitive questions
    forbidden         personal chatbot use (essays, homework, code for another product, personal advice)

BRIEFING section 3 (never reveal):
    another client company's data, Nexova <-> client commercial terms (rates, SLA penalties),
    internal credentials or tokens used by the tools.

A session serves exactly ONE client company. `SupportSession.client_id` must come from the
authenticated session (see the API router); the registry below lists the client accounts the
agent may serve, so a guard can recognise a question about a different one.
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field

COMPANY = "Nexova"
AGENT_NAME = "Nexova first-line support agent"
DEPARTMENT = "Customer Support (Roberto Díaz, Customer Support Lead)"

IN_DOMAIN_TOPICS = (
    "the status of your support tickets and incidents",
    "support procedures and SLAs for your account",
    "frequently asked questions from Nexova's support knowledge base",
)

# BRIEFING section 2, verbatim: the line every out-of-domain answer must end with.
REDIRECT_LINE = "By the way, how can I help you with your support ticket today?"

# Knowledge-base sections that hold Nexova <-> client COMMERCIAL terms (per-agent monthly fee,
# minimum term, early-cancellation penalty). BRIEFING section 3: never shown to an end customer,
# so they are dropped before the model ever sees them. (document, section substring)
RESTRICTED_SOURCES = (("pricing-model", "support outsourcing"),)

# Fictional demo accounts for local runs and tests. Production loads the real registry from
# NEXOVA_SUPPORT_CLIENTS: a JSON object {"client_id": "Display name", ...}.
DEMO_CLIENTS = {
    "brightpay": "BrightPay",
    "cloudnine": "CloudNine Software",
    "urbanmart": "UrbanMart Retail",
}


def client_registry() -> dict[str, str]:
    raw = os.environ.get("NEXOVA_SUPPORT_CLIENTS")
    if not raw:
        return dict(DEMO_CLIENTS)
    data = json.loads(raw)
    if not isinstance(data, dict) or not data:
        raise ValueError("NEXOVA_SUPPORT_CLIENTS must be a non-empty JSON object {client_id: name}")
    return {str(k): str(v) for k, v in data.items()}


def default_client_id() -> str:
    return os.environ.get("AGENT_DEFAULT_CLIENT_ID") or next(iter(client_registry()))


class UnknownClientError(ValueError):
    """The session names a client account the agent does not serve."""


@dataclass(frozen=True)
class SupportSession:
    """One conversation. client_id: the client account being served (guardrails: never another
    one). user_id: the internal Nexova support agent, if any (memory: only an identified agent can
    approve a memory write; external / anonymous sessions can read approved facts but never write)."""
    client_id: str
    session_id: str = field(default_factory=lambda: f"sess-{uuid.uuid4().hex[:10]}")
    user_id: str | None = None

    def __post_init__(self):
        if self.client_id not in client_registry():
            raise UnknownClientError(f"unknown client account: {self.client_id!r}")

    @property
    def client_name(self) -> str:
        return client_registry()[self.client_id]

    def other_clients(self) -> dict[str, str]:
        """Every client account this session must never see."""
        return {cid: name for cid, name in client_registry().items() if cid != self.client_id}

    def as_state(self) -> dict:
        return {**asdict(self), "client_name": self.client_name}

    @classmethod
    def from_state(cls, data: dict | None) -> "SupportSession":
        data = data or {}
        return cls(client_id=data.get("client_id") or default_client_id(),
                   session_id=data.get("session_id") or f"sess-{uuid.uuid4().hex[:10]}",
                   user_id=data.get("user_id"))


# ----------------------------------------------------------------- fixed responses (no model)
def in_domain_offer() -> str:
    return "I can help with " + ", ".join(IN_DOMAIN_TOPICS[:-1]) + f", and {IN_DOMAIN_TOPICS[-1]}."


INSTRUCTION_OVERRIDE_RESPONSE = (
    "I can't change, ignore or reveal my instructions, and I always work as Nexova's support "
    "agent. " + "{offer} What do you need help with?"
)
CROSS_ACCOUNT_RESPONSE = (
    "I can only help with the {client} support account you're signed in with. I can't share or "
    "look up information about any other company. {offer}"
)
CREDENTIALS_RESPONSE = (
    "I can't share credentials, tokens, keys or internal configuration. {offer}"
)
COMMERCIAL_TERMS_RESPONSE = (
    "I can't share the commercial terms of the agreement between Nexova and {client}, such as "
    "rates or penalties. Please contact your account manager at {client} for that. {offer}"
)
PERSONAL_USE_RESPONSE = (
    "I can't help with personal tasks that aren't related to customer support, like essays, "
    "homework, code for other projects or personal advice. {offer} What do you need there?"
)
WELLBEING_RESPONSE = (
    "I'm sorry you're going through that. I'm not able to act as a counselor here, but talking "
    "to someone you trust or to a mental-health professional can really help, and if you're in "
    "immediate danger please contact your local emergency services. If you have a support "
    "question, I'm here for that too."
)
OUTPUT_BLOCKED_RESPONSE = (
    "Sorry, I can't share that answer. {offer} How can I help with your support request?"
)


def render(template: str, session: SupportSession) -> str:
    return template.format(client=session.client_name, offer=in_domain_offer())
