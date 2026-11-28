"""Contracts for the semantic (journey-level) judge.

Separate from ``evaluation/judge.py`` on purpose. That module is the organisers' PASS/FAIL
harness for their own 12-criterion rubric and its numbers are reported to them; this one is
an internal diagnostic that scores J01-J10 on 0-4 and turns what it finds into C.5 feedback.
Neither reads the other's output, and nothing here recomputes an official metric.

Three distinctions are load-bearing and are encoded in the types rather than in prose:

* **A status is not a score.** ``evaluated`` carries a score; ``not_applicable`` and
  ``insufficient_evidence`` carry none and must never be read as a pass or a 4.
* **An evidence ref is a claim about the trace.** Every ref a finding cites is checked
  against an index built from the trace itself (:mod:`.evidence`). A ref that is not in the
  index means the finding is discarded, not downgraded.
* **A cause is suspected until something other than the model says otherwise.**
  ``confirmation`` separates what was observed, what the model suspects, and what a
  deterministic rule in :mod:`.attribution` verified.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Rubric criteria of this judge. Fixed here so a config file cannot silently add one.
CRITERION_IDS: tuple[str, ...] = (
    "J01", "J02", "J03", "J04", "J05", "J06", "J07", "J08", "J09", "J10")

#: Failure attribution labels. ``insufficient_evidence`` is a real answer, not a fallback
#: for a model that could not decide: it means the trace does not contain what deciding
#: would need, and it never reaches a learning loop.
CAUSES: tuple[str, ...] = (
    "agent_reasoning", "intent_gap", "knowledge_gap", "retrieval_gap", "skill_gap",
    "memory_write", "memory_retrieval", "context_assembly", "business_guard",
    "tool_failure", "runtime_failure", "simulator_defect", "dataset_defect",
    "insufficient_evidence")

#: Causes whose fix is a document or a skill, i.e. the only ones the learning loops accept.
LEARNABLE_CAUSES: frozenset[str] = frozenset({
    "knowledge_gap", "skill_gap", "agent_reasoning", "intent_gap", "memory_retrieval",
    "memory_write", "context_assembly", "retrieval_gap", "business_guard", "tool_failure"})

#: Causes that say the *harness* is wrong, not the agent. Diagnostics only, never learning.
HARNESS_CAUSES: frozenset[str] = frozenset({
    "simulator_defect", "dataset_defect", "insufficient_evidence", "runtime_failure"})

Status = Literal["evaluated", "not_applicable", "insufficient_evidence"]
Severity = Literal["low", "medium", "high"]
Confirmation = Literal["observed", "suspected", "verified"]


class RawFinding(BaseModel):
    """One problem the model says it saw, in the model's own words. Not yet trusted.

    Strict: an unknown field, a cause outside :data:`CAUSES` or a missing evidence ref is a
    rejected answer (the evaluator retries), never a finding that quietly loses its cause.
    """

    model_config = ConfigDict(extra="forbid")

    call: str | None = None
    turn: int | None = Field(default=None, ge=1)
    observed: str = Field(min_length=1, max_length=2000)
    expected: str = Field(min_length=1, max_length=2000)
    evidence_refs: list[str] = Field(min_length=1)
    suspected_cause: Literal[CAUSES] = "insufficient_evidence"  # type: ignore[valid-type]
    severity: Severity = "medium"
    recommended_action: str = Field(min_length=1, max_length=2000)

    @field_validator("evidence_refs", mode="before")
    @classmethod
    def _listify(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return value

    @field_validator("evidence_refs")
    @classmethod
    def _nonblank(cls, value: list[str]) -> list[str]:
        refs = [ref.strip() for ref in value if isinstance(ref, str) and ref.strip()]
        if not refs:
            raise ValueError("a finding must cite at least one evidence ref")
        return refs


class CriterionResult(BaseModel):
    """The model's answer for one (journey, criterion) pair, before validation."""

    model_config = ConfigDict(extra="forbid")

    criterion_id: str
    status: Status
    score: int | None = Field(default=None, ge=0, le=4)
    rationale: str = Field(min_length=1, max_length=4000)
    findings: list[RawFinding] = Field(default_factory=list)

    @field_validator("criterion_id", mode="before")
    @classmethod
    def _upper(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("score")
    @classmethod
    def _score_matches_status(cls, value: int | None, info) -> int | None:
        status = info.data.get("status")
        if status == "evaluated" and value is None:
            raise ValueError("an evaluated criterion must carry a 0-4 score")
        if status != "evaluated" and value is not None:
            raise ValueError("only an evaluated criterion may carry a score")
        return value


class Finding(BaseModel):
    """A validated finding: what the report publishes and what C.5 may receive.

    Everything here either came from the trace or from a rule that read the trace. The
    model's wording survives in ``observed``/``expected``; its *cause* survives only as
    ``suspected``, and only a rule may mark one ``verified``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    finding_id: str
    criterion_id: str
    score: int | None = Field(default=None, ge=0, le=4)
    status: Status
    cause: Literal[CAUSES] = "insufficient_evidence"  # type: ignore[valid-type]
    confirmation: Confirmation = "suspected"
    severity: Severity = "medium"
    run_id: str
    variant: str
    seed: int | None = None
    scenario_id: str
    journey_id: str
    call: str | None = None
    turn: int | None = None
    observed: str
    expected: str
    evidence_refs: tuple[str, ...]
    suspected_cause: str
    recommended_action: str
    review_required: bool = True
    routing: str = "diagnostics"
    attribution_notes: tuple[str, ...] = ()

    @property
    def learnable(self) -> bool:
        """Whether a learning loop is allowed to see this at all."""
        return self.cause in LEARNABLE_CAUSES and self.cause not in HARNESS_CAUSES


class JourneyVerdict(BaseModel):
    """Every criterion for one journey, plus the usage it cost."""

    model_config = ConfigDict(extra="forbid")

    journey_id: str
    run_id: str
    variant: str
    seed: int | None = None
    scenario_id: str
    criteria: list[CriterionResult] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    rejected: list[dict] = Field(default_factory=list)
    errors: list[dict] = Field(default_factory=list)
    usage: dict = Field(default_factory=dict)
