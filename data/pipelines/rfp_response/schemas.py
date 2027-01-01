"""The evaluation stored with every draft, and the replies of the evaluator agents."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ReadabilityResult(BaseModel):
    passed: bool = Field(alias="pass")
    score: Optional[float]  # Flesch-Kincaid grade
    details: dict[str, Any] = Field(default_factory=dict)
    fixes: list[str] = Field(default_factory=list, exclude=True)  # goes into feedback_for_generator

    model_config = {"populate_by_name": True}


class RelevanceResult(BaseModel):
    passed: bool = Field(alias="pass")
    missing_aspects: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class ComplianceResult(BaseModel):
    passed: bool = Field(alias="pass")
    rule_ids: list[str] = Field(default_factory=list)  # broken rules, one per violation
    violations: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class EvaluationResult(BaseModel):
    department_id: str
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    overall_pass: bool
    feedback_for_generator: str
    iterations: int

    def stored(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


class PointVerdict(BaseModel):
    id: str
    why: str
    answered: bool


class RelevanceReply(BaseModel):
    points: list[PointVerdict]


class NamedClientsReply(BaseModel):
    client_references: list[str] = Field(default_factory=list)
