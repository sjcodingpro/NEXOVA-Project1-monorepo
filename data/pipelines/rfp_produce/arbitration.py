"""Conflicts between departments: BRIEFING section 7, one function per trigger.

The arbiters are fixed and the resolutions are rules. No model takes part.
"""
from __future__ import annotations

import re
from typing import Any

from data.pipelines.rfp_intake.briefing import CURRENCY_BY_HQ, DEPARTMENTS, SALES_DIRECTOR, ClientHQ
from data.pipelines.rfp_intake.grounding import fold
from data.pipelines.rfp_response.evaluators.guidelines import MIN_CLOSE_BUSINESS_DAYS

Commitments = dict[str, dict[str, Any]]  # department -> commitments.extract()


def _conflict(conflict_id: str, departments: list[str], arbiter: str, rule: str, resolution: str,
              changes: dict[str, str]) -> dict[str, Any]:
    return {"conflict_id": conflict_id, "departments": departments, "arbiter": arbiter, "rule": rule,
            "resolution": resolution, "changes": changes}


_MANAGEMENT = re.compile(r"\b(manag|leader|director|executive|supervis|mando|directiv|gerent|lider)")


def same_cohort(workstreams: dict[str, dict[str, Any]]) -> bool:
    """Is the training for the kind of people being hired? Decided from the Part 1 analysis."""
    def words(department: str) -> str:
        stream = workstreams.get(department) or {}
        return fold(" ".join([*(stream.get("key_aspects") or []),
                              *(v for v in (stream.get("figures") or {}).values() if v)]))

    roles, training = words("seleccion"), words("capacitacion")
    if re.search(r"new (hire|recruit|employee|manager)|nuev[oa]s (incorporaci|emplead|contrat)", training):
        return True
    return bool(_MANAGEMENT.search(roles) and _MANAGEMENT.search(training))


def ttc_vs_training_window(found: Commitments, workstreams: dict, metadata: dict) -> dict[str, Any] | None:
    if not {"seleccion", "capacitacion"} <= found.keys() or not same_cohort(workstreams):
        return None
    close, shortest = found["seleccion"]["last_close_days"], found["seleccion"]["shortest_close_days"]
    training = found["capacitacion"]
    changes = {}
    if close is None or shortest < MIN_CLOSE_BUSINESS_DAYS:
        changes["seleccion"] = (f"Commit to a realistic time-to-close of at least {MIN_CLOSE_BUSINESS_DAYS} business "
                                "days, taken from Nexova's averages.")
    else:
        # A training with no stated start could begin on signing, before anybody has been hired.
        start = training["training_start_days"]
        early = start is not None and start < close
        if early or not (training["starts_after_selection"] or start is not None):
            changes["capacitacion"] = (
                'Under "Duration and delivery format", write: "Training starts after the selection process closes, no '
                f'earlier than {close:g} business days after the contract is signed." Remove any earlier start.')
    if not changes:
        return None
    return _conflict("ttc-vs-training-window", ["seleccion", "capacitacion"], SALES_DIRECTOR,
                     "sequence-training-after-selection",
                     "Training can't start before selection commits a realistic close date.", changes)


def support_sla_missing(found: Commitments, workstreams: dict, metadata: dict) -> dict[str, Any] | None:
    if "soporte" not in found or found["soporte"]["response_sla_hours"]:
        return None
    ours, theirs = found["soporte"]["support_agents"], found.get("seleccion", {}).get("support_agents")
    contradicted = bool(ours and theirs and ours != theirs)
    change = 'Under "Response SLA", commit to Nexova\'s 24-hour response SLA, in those words.'
    if contradicted:
        change += " Check that the number of agents can meet it: another section states a different number."
    return _conflict("support-sla-missing", ["soporte", "seleccion"] if contradicted else ["soporte"],
                     SALES_DIRECTOR if contradicted else DEPARTMENTS["soporte"].owner, "block-until-24h-sla",
                     "No approval until the 24-hour response SLA is explicit.", {"soporte": change})


def currency_mismatch(found: Commitments, workstreams: dict, metadata: dict) -> dict[str, Any] | None:
    hq = metadata.get("client_hq")
    if not hq:
        return None
    expected = CURRENCY_BY_HQ[ClientHQ(hq)]
    wrong = [d for d, c in found.items() if c["currencies"] and c["currencies"] != [expected]]
    if not wrong:
        return None
    change = (f"Quote only in {expected}, the currency of the client's headquarters, and remove any other currency. "
              "Don't convert amounts: one without a published price in that currency is to be confirmed.")
    return _conflict("currency-mismatch", wrong, SALES_DIRECTOR, "headquarters-currency",
                     f"Every section is rewritten to {expected}.", {d: change for d in wrong})


TRIGGERS = (currency_mismatch, support_sla_missing, ttc_vs_training_window)


def detect(found: Commitments, workstreams: dict[str, dict[str, Any]], metadata: dict[str, Any]) -> list[dict]:
    return [c for trigger in TRIGGERS if (c := trigger(found, workstreams, metadata))]
