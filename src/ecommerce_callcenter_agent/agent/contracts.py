"""Validated internal payloads; see docs/communication_contract.md.

Validation establishes structure, not identity evidence, PII safety or tool permission.
Those checks remain the responsibility of the trusted runtime and guards.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    JsonValue,
    StringConstraints,
    model_validator,
)
from typing_extensions import NotRequired, TypedDict

NonBlankString = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Channel = Literal["hotline", "chat_fanpage", "zalo_oa", "web_chat", "other"]
IdentityStatus = Literal["unverified", "ambiguous", "verified"]
Stage = Literal["S1", "S2", "S3", "S4", "S5", "S6", "H1"]


def _validate_date(value: str) -> str:
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected a calendar date in YYYY-MM-DD format")
    return value


BusinessDate = Annotated[str, AfterValidator(_validate_date)]


class ContractModel(BaseModel):
    """Reject coercion and undeclared fields at internal module boundaries."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Identifiers(TypedDict, total=False):
    """Lookup hints only; these values do not prove customer identity."""

    __pydantic_config__ = ConfigDict(extra="forbid", strict=True)
    phone: NonBlankString
    zalo_id: NonBlankString
    fb_id: NonBlankString


class AgentRequest(ContractModel):
    """Trusted adapter input; raw identifiers must not enter model context."""

    session_id: NonBlankString
    turn_id: NonBlankString
    message: NonBlankString
    channel: Channel
    call_date: BusinessDate
    identifiers: Identifiers


class Entity(ContractModel):
    name: NonBlankString
    value: JsonValue
    source_turn_id: NonBlankString
    source_text: NonBlankString

    @model_validator(mode="after")
    def require_known_value(self) -> Self:
        if self.value is None:
            raise ValueError("Unknown values belong in uncertainties, not null entities")
        return self


class PerceptionResult(ContractModel):
    intent: NonBlankString
    entities: list[Entity]
    uncertainties: list[NonBlankString]


class IdentityResult(ContractModel):
    identity_status: IdentityStatus
    customer_ref: NonBlankString | None
    reason: Literal[
        "no_identifier", "not_found", "multiple_candidates", "verification_required",
        "verified", "identity_changed", "lookup_failed",
    ]
    pending_checks: list[NonBlankString]
    identity_changed: bool

    @model_validator(mode="after")
    def validate_resolution(self) -> Self:
        if self.identity_status == "verified":
            if self.customer_ref is None or self.reason != "verified":
                raise ValueError("Verified identity requires a customer_ref and verified reason")
        elif self.customer_ref is not None or self.reason == "verified":
            raise ValueError("Unverified or ambiguous identity cannot expose a customer_ref")
        if (self.identity_status == "ambiguous") != (self.reason == "multiple_candidates"):
            raise ValueError("Ambiguous identity requires the multiple_candidates reason")
        if self.reason == "identity_changed" and not self.identity_changed:
            raise ValueError("identity_changed reason requires invalidation of prior identity")
        return self


class Error(ContractModel):
    """Safe error metadata, not an exception or a raw provider response."""

    code: NonBlankString
    message: NonBlankString
    source: Literal["adapter", "perception", "identity", "llm", "guard", "mcp", "harness"]


class ToolCall(TypedDict):
    """Executed BTC trace item: absence of result differs from JSON null."""

    __pydantic_config__ = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    name: NonBlankString
    args: dict[str, JsonValue]
    result: NotRequired[JsonValue]


class AgentResponse(ContractModel):
    session_id: NonBlankString
    turn_id: NonBlankString
    status: Literal["completed", "failed", "staff_owned"]
    reply: NonBlankString | None
    identity_status: IdentityStatus
    stop_reason: Literal[
        "final", "need_input", "tool_error", "loop_limit", "deadline", "staff_owned", "error",
    ]
    tool_calls: list[ToolCall]
    error: Error | None

    @model_validator(mode="after")
    def validate_completion(self) -> Self:
        if self.status == "completed":
            if self.reply is None or self.error is not None:
                raise ValueError("Completed turns require a reply and no error")
            if self.stop_reason in ("staff_owned", "error"):
                raise ValueError("Completed turns require a conversational stop reason")
        elif self.status == "failed":
            if self.reply is not None or self.error is None or self.stop_reason != "error":
                raise ValueError("Failed turns require error metadata, no reply and error stop reason")
        elif self.reply is not None or self.error is not None or self.stop_reason != "staff_owned":
            raise ValueError("Staff-owned turns cannot emit an agent reply or error")
        return self


class ProposedToolCall(ContractModel):
    """A proposal is not an executed ToolCall and cannot carry a result."""

    name: NonBlankString
    args: dict[str, JsonValue]


class PlanDecision(ContractModel):
    action: Literal["ask", "respond", "tool", "handoff"]
    stage: Stage
    missing_slots: list[NonBlankString]
    tool_calls: list[ProposedToolCall]
    evidence_refs: list[NonBlankString]
    stop_reason: NonBlankString | None
    draft_text: NonBlankString | None

    @model_validator(mode="after")
    def validate_action(self) -> Self:
        if self.action in ("ask", "respond"):
            if self.draft_text is None or self.tool_calls:
                raise ValueError("Ask/respond require a draft and no tool calls")
        elif self.action == "tool":
            if not self.tool_calls or self.draft_text is not None:
                raise ValueError("Tool action requires calls and no draft")
        # Handoff availability and its BTC brief are checked by the runtime guard.
        return self
