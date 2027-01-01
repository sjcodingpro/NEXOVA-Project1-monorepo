"""The human decision: what the owner is shown, and what the graph accepts back."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

# Rewrites per section, whoever asks for them (its owner or the arbitration).
MAX_REVISIONS = 3


class InvalidDecision(ValueError):
    """The message can be shown to the person who decided."""


class Decision(BaseModel):
    department: str
    decision: Literal["approve", "reject", "request_changes"]
    actor: str = Field(min_length=1)
    comment: Optional[str] = Field(default=None, max_length=2000)
    requested_changes: Optional[str] = Field(default=None, max_length=2000)
    conflict_id: Optional[str] = None  # set when the arbitration sends the section back

    @model_validator(mode="after")
    def has_a_reason(self) -> "Decision":
        if self.decision == "request_changes" and not (self.requested_changes or "").strip():
            raise ValueError("Say what has to change.")
        if self.decision == "reject" and not (self.comment or "").strip():
            raise ValueError("Say why the section is rejected.")
        return self


def actions(revisions: int) -> list[str]:
    """At the limit nothing is rewritten any more: a rejection is then final."""
    return ["approve", "reject"] if revisions >= MAX_REVISIONS else ["approve", "request_changes", "reject"]


def validate(answer: Any, department: str, revisions: int) -> Decision:
    """Guardrail on everything that comes back into the graph. Raises InvalidDecision."""
    try:
        decision = Decision.model_validate(answer)
    except ValueError as exc:
        errors = exc.errors() if hasattr(exc, "errors") else []
        message = errors[0]["msg"].removeprefix("Value error, ") if errors else "The decision is not valid."
        raise InvalidDecision(message) from exc
    if decision.department != department:
        raise InvalidDecision("The decision is for another department.")
    if decision.decision not in actions(revisions):
        raise InvalidDecision("This section can't be rewritten again. Approve it or reject it.")
    return decision
