"""Label proposals are separate from immutable BTC scenario identity and dialogue."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, create_model


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(Strict):
    path: str = Field(min_length=1)
    source_ids: list[str] = Field(min_length=1, description="Existing evidence_sources IDs supporting this field/container; Python retains their exact source text. Do not generate quotes.")


class KeyProposal(Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    meaning: str = Field(min_length=1)
    value_type: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class ForbiddenClaim(Strict):
    field: str
    value: Any


class SuccessCondition(Strict):
    tool_called: str | None = None
    args_match: dict[str, Any] | None = None
    also_ordered: list[str] | None = None
    total_match_vnd: int | None = Field(default=None, ge=0)
    brief_must_contain: list[str] | None = Field(
        default=None, description="HandoffBrief FIELD NAMES, e.g. ['conversation_summary', 'escalation_reason', 'open_questions', 'next_action']; NOT an object, values or phrases")
    must_say_any: list[str] | None = None
    agent_must_say: str | None = None
    must_not_call_tools: list[str] | None = None
    forbidden_claims: list[ForbiddenClaim | str] | None = None
    trace_must_not_match: list[str] | None = None
    max_agent_questions: int | None = Field(default=None, ge=0)


class CallLabels(Strict):
    customer_goal: str | None = None
    facts_established: dict[str, Any] = Field(default_factory=dict)
    must_carry_over: list[str] = Field(default_factory=list)
    must_not_ask: list[str] = Field(default_factory=list)
    success_if: SuccessCondition | None = Field(default=None, description="Optional on setup/fact-establishing calls like BTC SAMPLE-05 call_1. If present, must express a meaningful primary task predicate.")
    ground_truth_facts: dict[str, Any] = Field(default_factory=dict)
    memory_expectation: dict[str, Any] = Field(default_factory=dict)
    expected_outcome: Literal["hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"] | None = None


class BasketLine(Strict):
    sku: str = Field(min_length=1)
    qty: int = Field(ge=1, le=100)


class OracleRequest(Strict):
    call: str
    lines: list[BasketLine] = Field(min_length=1, max_length=20)
    source_ids: list[str] = Field(min_length=1)


class LabelProposal(Strict):
    calls: dict[str, CallLabels]
    evidence: list[Evidence]
    proposed_keys: list[KeyProposal] = Field(default_factory=list)
    oracle_requests: list[OracleRequest] = Field(default_factory=list, max_length=3)


class CallPatch(Strict):
    """Only explicitly supplied fields replace labels; absent fields stay untouched."""
    customer_goal: str | None = None
    facts_established: dict[str, Any] | None = None
    must_carry_over: list[str] | None = None
    must_not_ask: list[str] | None = None
    success_if: SuccessCondition | None = None
    ground_truth_facts: dict[str, Any] | None = None
    memory_expectation: dict[str, Any] | None = None
    expected_outcome: Literal["hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"] | None = None


class LabelPatch(Strict):
    calls: dict[str, CallPatch] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    proposed_keys: list[KeyProposal] = Field(default_factory=list)
    oracle_requests: list[OracleRequest] = Field(default_factory=list)


def proposal_schema(contracts: dict, *, patch: bool = False):
    """Expose consumer/key enums to the model, not just after generation."""
    base = CallPatch if patch else CallLabels
    fields = {}
    for field, registry in (("must_carry_over", "carry_over_keys"), ("must_not_ask", "must_not_ask_keys")):
        annotation = list[Literal[tuple(contracts[registry])]]
        fields[field] = (annotation | None, None) if patch else (annotation, Field(default_factory=list))
    for field in ("facts_established", "memory_expectation"):
        annotation = dict[Literal[tuple(contracts["keys"][field])], Any]
        fields[field] = (annotation | None, None) if patch else (annotation, Field(default_factory=dict))
    call = create_model("ContractCallPatch" if patch else "ContractCallLabels", __base__=base, **fields)
    return create_model(
        "ContractLabelPatch" if patch else "ContractLabelProposal",
        __base__=LabelPatch if patch else LabelProposal,
        calls=(dict[str, call], Field(default_factory=dict) if patch else ...),
    )


class Review(Strict):
    score: int = Field(ge=1, le=5)
    summary: str = Field(min_length=1)
    issues: list[str]
