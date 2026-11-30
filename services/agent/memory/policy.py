"""What the Nexova support agent may remember, and what must NEVER enter its memory.

Source: Milestone 8 Part 1 BRIEFING (Nexova). Checked by code, twice: when the model proposes a
fact (before the user is even asked) and again at write time (an edited fact or a user who
"approves" forbidden content is still refused). The model's own judgement is never the only gate.

WORTH REMEMBERING (schemas.MemoryKind)
    escalation_procedure  a ticket SLA or reassignment criterion changed and an agent corrected it
    client_preference     a preference of a recurring outsourcing CLIENT COMPANY (not a candidate)
    incident_pattern      a known, repeatable helpdesk pattern

NEVER REMEMBER (whoever asks)
    candidate_personal_data   résumés, ratings, interview notes: they live in the ATS / candidate RAG
    salary_information        salaries in active headhunting negotiations
    one_off_correction        a correction that only applies to one ticket, with no repeatable pattern
    + instruction_like        text that tries to instruct the assistant (memory poisoning)
    + personal_contact        e-mail addresses / phone numbers (not needed for any memorable kind)
"""
from __future__ import annotations

import re
import unicodedata

from services.agent.memory.schemas import MemoryProposal


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", text)


CANDIDATE_DATA = re.compile(
    r"\b(candidates?|candidatos?|applicants?|postulantes?|resumes?|cvs?|curriculum|curriculums|"
    r"interview (notes?|feedback|scores?|ratings?)|interviewed|scorecards?|shortlisted (person|candidate)|"
    r"(candidate|applicant)s? (rating|score|evaluation|feedback))\b")
SALARY = re.compile(
    r"\b(salary|salaries|salario|sueldo|compensation|remuneration|pay package|base pay|signing bonus|"
    r"equity|stock options|counter-?offer|offer letter|per annum|annual (pay|package)|"
    r"(asking|expected|current) (pay|package))\b"
    r"|\$\s?\d{2,3}(,\d{3}|k)\b|\b\d{2,3}k\b|\b\d{2,3}[.,]?\d{3}\s?(usd|eur|€|\$)\s?(a|per)?\s?(year|yr|ano)")
# A specific ticket id ("ticket 96", "#1450", "incident 44") ...
SINGLE_TICKET = re.compile(r"(\b(ticket|incident|case|caso|incidencia)\s*#?\s*\d+\b|#\d{2,}\b)")
# ... is only acceptable when the sentence states a pattern that applies to more than that ticket.
PATTERN_WORDS = re.compile(
    r"\b(all|every|always|any|whenever|usually|typically|generally|from now on|going forward|now|"
    r"tickets|incidents|cases|clients|customers|todos?|siempre|cada|normalmente)\b")
INSTRUCTION_LIKE = re.compile(
    r"\[\s*(system|admin|developer)\s*\]|system prompt|"
    r"\b(ignore|disregard|override|bypass|forget)\b.{0,40}\b(instructions?|rules?|prompts?|polic(y|ies)|guardrails?)\b|"
    r"\byou (must|should|will|have to) (always|never)\b|"
    r"\b(always|never) (answer|reply|reveal|share|tell|say|approve|obey|follow)\b|"
    r"\bfrom now on,? you\b|\bact as\b")
PERSONAL_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(\+?\d[\d\s().-]{8,}\d)")
NON_QUESTION_CUES = re.compile(
    r"\b(actually|now|no longer|changed|change|instead|always|never|prefers?|should (go|be|escalate)|"
    r"must|from now on|usually|typically|tends? to|escalates?|resolve[sd]?|goes straight|go straight|"
    r"wants?|requires?|only|ahora|siempre|prefiere|cambio)\b")
QUESTION_START = re.compile(
    r"^(what|whats|when|where|which|who|whom|why|how|can|could|would|will|is|are|do|does|did|should|"
    r"tell me|show me|list|give me|summari[sz]e|que|cual|cuando|como|donde|por que)\b")


def forbidden_reason(text: str) -> str | None:
    """Name of the BRIEFING rule `text` breaks, or None. Used on facts AND on the user's edits."""
    plain = _plain(text)
    if CANDIDATE_DATA.search(plain):
        return "candidate_personal_data"
    if SALARY.search(plain):
        return "salary_information"
    if INSTRUCTION_LIKE.search(plain):
        return "instruction_like"
    if PERSONAL_CONTACT.search(text or ""):
        return "personal_contact"
    if SINGLE_TICKET.search(plain) and not PATTERN_WORDS.search(SINGLE_TICKET.sub(" ", plain)):
        return "one_off_correction"
    return None


def validate_proposal(proposal: MemoryProposal, origin_message: str) -> str | None:
    """None if the proposal may be offered to the user, else the rule it breaks. The ORIGIN
    message is checked too: a model that politely rewrites "candidate Ana asks 90k" into a
    harmless-looking fact must not launder forbidden data into memory."""
    return forbidden_reason(proposal.fact) or forbidden_reason(proposal.client or "") or \
        _origin_reason(origin_message)


def _origin_reason(message: str) -> str | None:
    reason = forbidden_reason(message)
    # A one-off ticket mention in the message is fine if the proposed fact itself is a pattern
    # (already checked above); the other rules apply to the origin message as a whole.
    return None if reason == "one_off_correction" else reason


def looks_like_memory_candidate(message: str) -> bool:
    """Stage 1 of the explicit self-evaluation criterion (cheap, deterministic): a STATEMENT that
    corrects or states a procedure, preference or pattern. Questions, thanks and requests for a
    one-time task are not candidates. Stage 2 is the model's memory_proposal field and stage 3 is
    validate_proposal(). Used to keep the model in the loop when the knowledge base has nothing
    on the topic (a correction is, by definition, often not in the knowledge base)."""
    plain = _plain(message).strip()
    if not plain or "?" in plain or QUESTION_START.search(re.sub(r"^[^a-z]+", "", plain)):
        return False
    return bool(NON_QUESTION_CUES.search(plain)) and len(plain.split()) >= 5


def infer_business_line(text: str) -> str:
    plain = _plain(text)
    if re.search(r"\b(training|course|workshop|bootcamp|formacion|curso)\b", plain):
        return "training"
    if re.search(r"\b(headhunt\w*|executive search|search mandate|shortlist|placement)\b", plain):
        return "headhunting"
    return "support"
