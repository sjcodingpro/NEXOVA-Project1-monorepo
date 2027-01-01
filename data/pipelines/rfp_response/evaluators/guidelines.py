"""Compliance evaluator: the rules of BRIEFING section 5, checked one by one against the text.

Everything that can be checked by code is. A model is only used to spot a client named as a
reference, because there is no list of Nexova's clients to compare with.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, NamedTuple

from data.pipelines.rfp_intake import llm
from data.pipelines.rfp_intake.briefing import CURRENCY_BY_HQ, ClientHQ
from data.pipelines.rfp_intake.grounding import WORD_TO_NUMBER, appears_in, fold, numbers_in
from data.pipelines.rfp_response.schemas import ComplianceResult, NamedClientsReply

MIN_CLOSE_BUSINESS_DAYS = 15
GUARANTEE_DAYS = 90
SUPPORT_SLA_HOURS = 24


class Context(NamedTuple):
    """What the rules need to know besides the draft."""
    department: str
    metadata: dict[str, Any]
    workstream: dict[str, Any]
    facts: list[str]
    other_clients: list[str]


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


_NEGATED = re.compile(r"\b(do(es)? not|don't|doesn't|cannot|can't|will not|won't)\s+(include|offer|provide|apply|cover|"
                      r"commit)|\bexclud", re.I)


# --- rules -------------------------------------------------------------------------------------
def guarantee(draft: str, ctx: Context) -> str | None:
    for s in sentences(draft):
        if re.search(r"\b90[\s-]*days?\b|\bninety[\s-]*days?\b", s, re.I) and re.search(r"satisfaction", s, re.I) \
                and re.search(r"guarantee", s, re.I) and not _NEGATED.search(s):
            return None
    return f"The {GUARANTEE_DAYS}-day satisfaction guarantee is not stated."


CURRENCY_PATTERNS = {"EUR": re.compile(r"\bEUR\b|€|\beuros?\b", re.I),
             "USD": re.compile(r"\bUSD\b|\$|\bdollars?\b", re.I),
             "another currency": re.compile(r"\b(GBP|MXN|CHF)\b|£|\bpounds?\b|\bpesos?\b", re.I)}


def currency(draft: str, ctx: Context) -> str | None:
    hq = ctx.metadata.get("client_hq")
    if not hq:
        return "The client's headquarters are unknown, so the currency (EUR or USD) can't be decided."
    expected = CURRENCY_BY_HQ[ClientHQ(hq)]
    wrong = [name for name, pattern in CURRENCY_PATTERNS.items() if name != expected and pattern.search(draft)]
    if wrong:
        return f"It mentions {', '.join(wrong)}. A client headquartered in {hq} is quoted only in {expected}."
    if not CURRENCY_PATTERNS[expected].search(draft):
        return f"The currency is not stated. Pricing for this client is in {expected}."
    return None


_DURATION = re.compile(r"\b(\d+|[a-z]+)(?:\s*(?:-|–|to|or)\s*(\d+|[a-z]+))?[\s-]+(business |working |calendar )?"
                       r"(day|week|month)s?\b", re.I)
_DAYS_PER_UNIT = {"day": 1.0, "week": 5.0, "month": 21.0}
_CLOSING = re.compile(r"time[\s-]to[\s-](close|hire|fill)|\bclos(e|es|ed|ing)\b|\bfill(ed|ing)?\b|\bhir(e|es|ed|ing)\b|"
                      r"\bplace(d|ment|ments)\b|\bin (post|place)\b", re.I)
_NOT_CLOSING = re.compile(r"guarantee|replace|leav|install?ment|billed|invoice|%|not (be )?(shorter|less)|minimum|"
                          r"at least", re.I)


def business_days(text: str) -> list[float]:
    """Every duration in the text, in business days. A range counts as its shortest end."""
    found = []
    for first, _, kind, unit in _DURATION.findall(text):
        number = first if first.isdigit() else WORD_TO_NUMBER.get(first.lower())
        if number is None:
            continue
        days = float(number) * _DAYS_PER_UNIT[unit.lower()]
        found.append(days * 5 / 7 if kind.strip().lower() == "calendar" else days)
    return found


def closing_times(draft: str) -> list[tuple[float, str]]:
    """(shortest business days, text) of each statement about when a role is closed."""
    found = []
    for sentence in sentences(draft):
        for clause in re.split(r",|\band\b|\bthen\b|\bbut\b", sentence):
            if not _CLOSING.search(clause) or _NOT_CLOSING.search(clause):
                continue
            found += [(days, clause.strip(" -*")) for days in business_days(clause)]
    return found


def time_to_close(draft: str, ctx: Context) -> str | None:
    times = closing_times(draft)
    short = [text for days, text in times if days < MIN_CLOSE_BUSINESS_DAYS]
    if short:
        return f'It commits to less than {MIN_CLOSE_BUSINESS_DAYS} business days: "{short[0]}".'
    return None if times else "The estimated time-to-close is not stated in business days."


def support_sla(draft: str, ctx: Context) -> str | None:
    for s in sentences(draft):
        if re.search(r"\b(24|twenty-four)[\s-]*(hours?|h)\b", s, re.I) and re.search(r"respon|\bSLA\b", s, re.I) \
                and not _NEGATED.search(s):
            return None
    return f"The {SUPPORT_SLA_HOURS}-hour response SLA is not stated."


NAMES_SYSTEM = f"""\
You check a section of a proposal written by Nexova. List every company, brand or organisation that
the text presents as a client or a past project of Nexova, by its real name. The company the proposal
is addressed to is not a reference, unless the text presents it as an existing client. Anonymous
descriptions such as "a retail-sector client" are fine.

{llm.UNTRUSTED_NOTE}

Reply with only this JSON object: {{"client_references": ["Name as written"]}}"""


def client_names(draft: str, ctx: Context) -> str | None:
    client = ctx.metadata.get("client_name") or "unknown"
    reply = llm.ask(NAMES_SYSTEM, llm.document(f"ADDRESSED TO\n{client}\n\nSECTION\n{draft}"), NamedClientsReply)
    named = [n for n in reply.client_references
             if appears_in(n, draft) and not appears_in(n, client) and fold(n) != "nexova"]
    # Clients of other tickets, whatever the model says. Legal forms (", S.A.") are not written in prose.
    text = f" {re.sub(r'[^\w]+', ' ', fold(draft))} "
    for other in ctx.other_clients:
        short = re.sub(r"[^\w]+", " ", fold(other.split(",")[0])).strip()
        if short and not appears_in(short, client) and f" {short} " in text:
            named.append(other)
    return f"It names a client as a reference: {', '.join(dict.fromkeys(named))}." if named else None


def _allowed_numbers(ctx: Context) -> set[str]:
    brief = json.dumps([ctx.workstream.get(k) for k in ("key_aspects", "figures", "open_questions", "agreed_changes")]
                       + [ctx.metadata], ensure_ascii=False)
    from_facts = numbers_in("\n".join(ctx.facts), source=True)
    allowed = numbers_in(brief, source=True) | from_facts
    allowed |= {str(GUARANTEE_DAYS), str(SUPPORT_SLA_HOURS), str(MIN_CLOSE_BUSINESS_DAYS)}
    whole = {int(n) for n in from_facts if n.isdigit()}
    allowed |= {str(n * 5) for n in whole}  # weeks written as business days
    headcount = numbers_in(str((ctx.workstream.get("figures") or {}).get("agents") or ""))
    return allowed | {str(int(h) * n) for h in headcount if h.isdigit() for n in whole}  # agents x fee


def invented_figures(draft: str, ctx: Context) -> str | None:
    text = re.sub(r"^\s*\d+[.)]\s", "", draft, flags=re.M)  # list numbers
    unknown = sorted(numbers_in(text) - _allowed_numbers(ctx))
    return f"These figures are not in the RFP analysis or Nexova's facts: {', '.join(unknown)}." if unknown else None


class Rule(NamedTuple):
    id: str
    check: Callable[[str, Context], str | None]
    fix: str
    departments: tuple[str, ...] = ("seleccion", "capacitacion", "soporte")


RULES = (
    Rule("NEXOVA_90_DAY_GUARANTEE", guarantee,
         'Under Guarantee, write that "Nexova\'s standard 90-day satisfaction guarantee is included".'),
    Rule("NEXOVA_CURRENCY_BY_HQ", currency,
         "Use only the client's currency and write its code under Pricing. Remove other currencies. Don't convert: "
         "an amount without a published price in that currency is to be confirmed."),
    Rule("NEXOVA_MIN_TIME_TO_CLOSE", time_to_close,
         'Write "Estimated time-to-close: N business days" from Nexova\'s averages, never below 15, and remove any '
         "shorter promise.", ("seleccion",)),
    Rule("NEXOVA_SUPPORT_24H_SLA", support_sla,
         'Under Response SLA, write that Nexova commits to a "24-hour response SLA".', ("soporte",)),
    Rule("NEXOVA_ANONYMOUS_REFERENCES", client_names,
         'Replace the name with an anonymous description, such as "a retail-sector client".'),
    # BRIEFING section 2.3: never invent figures.
    Rule("NEXOVA_NO_INVENTED_FIGURES", invented_figures,
         'Remove them, or write "to be confirmed" in their place.'),
)
FIX_BY_RULE = {r.id: r.fix for r in RULES}


# Models sometimes write "90\u2011day" with a non-breaking hyphen, or "1,800\u00a0USD".
_TYPOGRAPHY = str.maketrans({"\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " "})


def plain_typography(text: str) -> str:
    return text.translate(_TYPOGRAPHY)


def evaluate(draft: str, ctx: Context) -> ComplianceResult:
    draft = plain_typography(draft)
    broken = [(r.id, v) for r in RULES if ctx.department in r.departments and (v := r.check(draft, ctx))]
    return ComplianceResult(**{"pass": not broken}, rule_ids=[i for i, _ in broken], violations=[v for _, v in broken])
