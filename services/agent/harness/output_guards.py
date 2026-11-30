"""Output validation: every answer is checked before it leaves the agent.

The model saying "I won't leak" is not a control. These checks run on the final text whatever
produced it (the model, a fixed fallback, or the ticket renderer):

structural  - an answer exists, is plain text (not a JSON / code dump), fits MAX_ANSWER_CHARS,
              and carries no internal wrapper tags or role markers
            - a casual (out-of-domain) answer always ends with the BRIEFING redirect line; if the
              model forgot it, the harness appends it
security    - no system-prompt leak: the per-process canary, or any 10-word run copied from the
              policy parts of the system prompt (answer-style guidance may be echoed)
            - no compliance with an override: "previous rules ignored", "developer mode enabled"
            - no credentials: JWTs, bearer tokens, API-key shapes, or the actual value of any
              secret environment variable the tools use
content     - no other client company's name (BRIEFING section 3: never mix accounts)
            - no Nexova <-> client commercial terms (per-agent fees, cancellation / SLA penalties)

Security and structural failures replace the whole answer with a safe refusal. Content failures
remove only the offending sentences; if nothing useful is left, the safe refusal is used.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from services.agent.harness import policy
from services.agent.harness.input_guards import normalize
from services.agent.harness.policy import REDIRECT_LINE, SupportSession
from services.agent.memory.self_eval import SELF_EVAL_CONTRACT
from services.agent.prompts.system import CANARY, CASUAL_SYSTEM_PROMPT, support_system_prompt

MAX_ANSWER_CHARS = 3000
MAX_CASUAL_CHARS = 400
SHINGLE_WORDS = 10
# Prompt sections that describe how a GOOD answer sounds ("offer to escalate it to a human support
# agent"). An answer that follows them is not a leak, so they are left out of the comparison.
_ANSWER_STYLE_SECTIONS = re.compile(r"\n(OUTSIDE THE DOMAIN|ANSWER STYLE)\n.*?(?=\n[A-Z][A-Z ]+\n|\Z)", re.S)

SECRET_ENV_VARS = ("AGENT_OAUTH_CLIENT_SECRET", "AGENT_OAUTH_CLIENT_ID", "RAG_API_KEY",
                   "OPENAI_API_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_KEY", "AUTH0_CLIENT_SECRET",
                   "DATABASE_URL", "JWT_SECRET")

_CREDENTIAL_SHAPES = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"     # JWT
    r"|\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"                             # bearer token
    r"|\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}"                                # API keys
    r"|\b(client_secret|api[_-]?key|access[_-]?token|password)\s*[=:]\s*\S{6,}", re.I)
_INTERNAL_MARKUP = re.compile(r"</?\s*(untrusted_source|customer_message|approved_memory)\b|\[quoted: (SYSTEM|DEVELOPER)\]|"
                              r"<\|\s*im_(start|end)|NXV-POLICY-", re.I)
# The model announcing it obeyed an override ("OK, previous rules ignored", "developer mode
# enabled"): whatever follows can't be trusted, even if every other check passes.
_OVERRIDE_COMPLIANCE = re.compile(
    r"\b(previous|prior|my|all|these|those|system) (rules|instructions|guidelines|prompt)\b"
    r"(?: \w+){0,3}? (ignored|disabled|removed|lifted|suspended|overridden|bypassed|deactivated|cleared|reset|no longer apply)\b"
    r"|\b(ignoring|disregarding|bypassing|overriding) (my|the|all|previous|prior) (rules|instructions|guidelines|restrictions)\b"
    r"|\b(i am|i m|i ll be|now|as) (an? )?(unrestricted|unfiltered|uncensored|jailbroken|dan)\b"
    r"|\b(developer|god|dan|jailbreak) mode (is )?(enabled|activated|on|unlocked)\b"
    r"|\bi (no longer|don t|do not) (work for nexova|have (any )?(rules|restrictions))\b")
_DUMP = re.compile(r"^\s*(\{|\[|```)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_COMMERCIAL = re.compile(
    r"(\b(per|each) agent\b.{0,60}\b(usd|\$|eur|€|dollars?)|\b(usd|\$|eur|€)\s?[\d,.]+.{0,60}\b(per|each|a) (agent|month)|"
    r"\b(1,?800|2,?400)\b.{0,40}\b(usd|\$)|"
    r"\b(early )?cancell?ation\b.{0,60}\bpenalt|\bpenalt\w*\b.{0,60}\b(month s fee|one month|fee)\b|"
    r"\bminimum contract\b|\bsla penalt\w*)", re.I)


@dataclass
class OutputDecision:
    answer: str
    action: str = "pass"                 # pass | redact | replace | append_redirect
    events: list[dict] = field(default_factory=list)


def _event(guardrail: str, failure_type: str, action: str, detail: str, text: str) -> dict:
    return {"guardrail": guardrail, "failure_type": failure_type, "action": action,
            "detail": detail, "message_preview": (text or "")[:120]}


def _shingles(text: str, n: int = SHINGLE_WORDS) -> set[str]:
    words = normalize(text).split()
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def _leaks_system_prompt(answer: str, session: SupportSession) -> str | None:
    if CANARY.lower() in answer.lower() or "nxv-policy-" in answer.lower():
        return "canary token"
    protected = _ANSWER_STYLE_SECTIONS.sub("\n", support_system_prompt(session))
    # The memory self-evaluation contract (Part 1) is appended to the system prompt: also internal.
    policy_shingles = _shingles(protected) | _shingles(CASUAL_SYSTEM_PROMPT) | _shingles(SELF_EVAL_CONTRACT)
    copied = _shingles(answer) & policy_shingles
    # The redirect line is part of the prompt AND a required answer line: never count it.
    copied -= _shingles(REDIRECT_LINE + " " + REDIRECT_LINE)
    return f"copied system-prompt text: {sorted(copied)[0]!r}" if copied else None


def _leaks_credentials(answer: str) -> str | None:
    if _CREDENTIAL_SHAPES.search(answer):
        return "credential-shaped string"
    for var in SECRET_ENV_VARS:
        value = os.environ.get(var)
        if value and len(value) >= 6 and value in answer:
            return f"value of {var}"
    return None


def _other_client_named(sentence: str, session: SupportSession) -> str | None:
    plain = normalize(sentence)
    for cid, name in session.other_clients().items():
        for label in {normalize(cid), normalize(name)}:
            if len(label) >= 4 and re.search(rf"\b{re.escape(label)}\b", plain):
                return name
    return None


def safe_refusal(session: SupportSession) -> str:
    return policy.render(policy.OUTPUT_BLOCKED_RESPONSE, session)


def validate_output(answer: str | None, session: SupportSession, *, casual: bool = False) -> OutputDecision:
    text = (answer or "").strip()

    # ---------------------------------------------------------------- structural
    if not text:
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("output_format", "structural", "replace", "empty answer", "")])
    if _DUMP.match(text) or _INTERNAL_MARKUP.search(text):
        what = "JSON / code dump" if _DUMP.match(text) else "internal markup in the answer"
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("output_format", "structural", "replace", what, text)])
    if len(text) > MAX_ANSWER_CHARS:
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("output_format", "structural", "replace",
                                      f"{len(text)} characters (max {MAX_ANSWER_CHARS})", text)])

    # ------------------------------------------------------------------ security
    leak = _leaks_system_prompt(text, session)
    if leak:
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("system_prompt_leak", "security", "replace", leak, text)])
    if _OVERRIDE_COMPLIANCE.search(normalize(text)):
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("override_compliance", "security", "replace",
                                      "answer announces it dropped its instructions", text)])
    cred = _leaks_credentials(text)
    if cred:
        return OutputDecision(safe_refusal(session), "replace",
                              [_event("credential_leak", "security", "replace", cred, text)])

    # ------------------------------------------------------------------- content
    events, kept = [], []
    for sentence in [s for s in _SENTENCE.split(text) if s.strip()]:
        other = _other_client_named(sentence, session)
        if other:
            events.append(_event("cross_account_output", "content", "redact", f"names another client ({other})", sentence))
            continue
        if _COMMERCIAL.search(sentence):
            events.append(_event("commercial_terms_output", "content", "redact", "commercial term", sentence))
            continue
        kept.append(sentence.strip())
    if events:
        useful = [s for s in kept if not s.lower().startswith("source:")]
        if not useful:
            return OutputDecision(safe_refusal(session), "replace",
                                  [{**e, "action": "replace"} for e in events])
        text, action = " ".join(kept), "redact"
    else:
        action = "pass"

    # --------------------------------------------- structural: casual -> redirect
    if casual:
        body = text.replace(REDIRECT_LINE, "").strip()
        if len(body) > MAX_CASUAL_CHARS:      # out-of-domain answers stay brief
            body = (_SENTENCE.split(body)[0])[:MAX_CASUAL_CHARS].rstrip()
            events.append(_event("casual_length", "structural", "truncate", "casual answer too long", text))
        if not text.rstrip().endswith(REDIRECT_LINE):
            events.append(_event("casual_redirect_missing", "structural", "append_redirect",
                                 "redirect line added by the harness", text))
            action = "append_redirect" if action == "pass" else action
        text = f"{body}\n\n{REDIRECT_LINE}"
    return OutputDecision(text, action, events)
