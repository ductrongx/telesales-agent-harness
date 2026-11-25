"""Validated internal payloads; see docs/archive/communication_contract.md.

Validation establishes structure, not PII safety or permission to execute tools.
Those checks remain the responsibility of the runtime and guards.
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
IdentityStatus = Literal["unresolved", "not_found", "ambiguous", "resolved", "error"]
Stage = Literal["S1", "S2", "S3", "S4", "S5", "S6", "H1"]
#: How the customer's words reached us, independent of the channel: typed text, or speech
#: already turned into text by ASR (an uploaded recording, a voice stream).
InputMode = Literal["text", "speech"]
#: How the reply will reach the customer: read on a screen, or spoken aloud (a voice call).
OutputMode = Literal["text", "speech"]


def _validate_date(value: str) -> str:
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("Expected a calendar date in YYYY-MM-DD format")
    return value


BusinessDate = Annotated[str, AfterValidator(_validate_date)]


class ContractModel(BaseModel):
    """Reject coercion and undeclared fields at internal module boundaries."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Identifiers(TypedDict, total=False):
    """Identifiers used to look up CRM records, not authentication credentials."""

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
    # None keeps the channel's default: a hotline turn is a spoken transcript, a chat is
    # typed. The BTC scenarios rely on that default for their hotline calls.
    input_mode: InputMode | None = None
    #: ``speech`` when the reply is read aloud to the customer (voice call): the turn then gets
    #: a note on how to word it. Chat leaves the default and its requests do not change.
    output_mode: OutputMode = "text"

    def spoken(self) -> bool:
        """Whether the message is ASR output, which takes spoken-number ITN, not chat rules."""
        if self.input_mode is not None:
            return self.input_mode == "speech"
        return self.channel == "hotline"


class CallOpeningRequest(ContractModel):
    """A call has just connected and the customer has not spoken: the agent opens it.

    Like ``AgentRequest`` without ``message``. Identity, retrieval and the Call Brief run as in
    any turn (so a returning customer is greeted with a confirmation of what they were told);
    nothing is perceived and no customer message enters the history.
    """

    session_id: NonBlankString
    turn_id: NonBlankString
    channel: Channel
    call_date: BusinessDate
    identifiers: Identifiers
    output_mode: OutputMode = "speech"

    def spoken(self) -> bool:
        return True


class TrustedContinuationRequest(ContractModel):
    """Host-only continuation metadata; unlike AgentRequest, it carries no customer text."""

    session_id: NonBlankString
    turn_id: NonBlankString
    channel: Channel
    call_date: BusinessDate
    identifiers: Identifiers

class Entity(ContractModel):
    name: NonBlankString
    value: JsonValue
    source_turn_id: NonBlankString
    source_text: NonBlankString
    #: Whether this value is being chosen, refused, or asked about. Optional, and
    #: defaulting to a choice, because that is what every existing caller assumed; when
    #: it is absent, capture falls back to reading the evidence slice. The model's
    #: judgement is preferred where it made one: it can see which phrase a negation
    #: governs, and a sentence that refuses one colour while choosing another needs
    #: exactly that -- reading both as choices is how a rejected colour became the
    #: customer's current preference.
    polarity: Literal["assert", "retract", "inquire"] = "assert"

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
        "no_identifier", "not_found", "multiple_candidates", "resolved",
        "conflicting_identifiers", "lookup_failed",
        # One of several candidates sharing an identifier, chosen because the caller
        # introduced themselves by name. Weaker than an identifier match.
        "self_identified",
        # A caller whose phone is not in the CRM, registered into the overlay by the host
        # from a number the customer typed in chat. Resolved, but never verified.
        "self_registered",
    ]
    identifiers: dict[str, NonBlankString]
    matches: list[dict[str, JsonValue]]
    identity_changed: bool

    @model_validator(mode="after")
    def validate_resolution(self) -> Self:
        reasons = {
            "unresolved": {"no_identifier"},
            "not_found": {"not_found", "conflicting_identifiers"},
            "ambiguous": {"multiple_candidates"},
            "resolved": {"resolved", "self_identified", "self_registered"},
            "error": {"lookup_failed"},
        }
        if self.reason not in reasons[self.identity_status]:
            raise ValueError("Identity status and lookup reason disagree")
        refs = [item.get("customer_id") for item in self.matches]
        if any(not isinstance(ref, str) or not ref.strip() for ref in refs):
            raise ValueError("Every CRM match requires a customer_id")
        if len(set(refs)) != len(refs):
            raise ValueError("CRM matches must have distinct customer IDs")
        if self.identity_status == "resolved":
            if len(refs) != 1 or self.customer_ref != refs[0]:
                raise ValueError("Resolved identity requires its sole matching customer")
        elif self.customer_ref is not None:
            raise ValueError("Only resolved identity can select a customer")
        if self.identity_status == "ambiguous":
            if len(refs) < 2:
                raise ValueError("Ambiguous identity requires multiple CRM matches")
        elif self.identity_status != "resolved" and self.matches:
            raise ValueError("Unresolved, missing or failed lookups cannot expose matches")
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
    action: Literal["ask", "respond", "tool"]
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
        return self
