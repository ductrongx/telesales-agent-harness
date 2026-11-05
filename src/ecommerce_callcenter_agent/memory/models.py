"""Typed domain records for long-term memory."""
from __future__ import annotations
import re

from datetime import date, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import (
    BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator,
)
from typing_extensions import Annotated

NonBlank = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]

def wire(annotation):
    """A field that also accepts its JSON wire form, under a strict model config."""
    return Annotated[annotation, Field(strict=False)]


WireDate = wire(date)
WireDateTime = wire(datetime)
WireRefs = wire(tuple[NonBlank, ...])
WireStrings = wire(tuple[str, ...])


class MemoryModel(BaseModel):
    """Reject coercion and undeclared fields, matching `contracts.ContractModel`."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class SourceKind(StrEnum):
    """Where a dataum came from. Orthogonal to outcome and to confirmation."""

    CUSTOMER_UTTERANCE = "customer_utterance"
    AGENT_CLAIM = "agent_claim"
    TOOL_RESULT = "tool_result"
    CRM_HISTORICAL = "crm_historical"


class ToolOutcome(StrEnum):
    """What a tool achieved. ``UNKNOWN`` is not a failure and not a success."""

    COMMITTED = "committed"
    UNKNOWN = "unknown"
    FAILED = "failed"


class ConfirmationStatus(StrEnum):
    """How far the customer went. ``INFERRED`` never reaches a stored fact."""

    INFERRED = "inferred"
    STATED = "stated"
    CONFIRMED = "confirmed"
    DISPUTED = "disputed"


class LifecycleStatus(StrEnum):
    """Whether the row still represents its key."""

    ACTIVE = "active"
    STALE = "stale"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
    DELETED = "deleted"


class PrivacyClass(StrEnum):
    FORBIDDEN = "forbidden"
    TRUSTED_ONLY = "trusted_only"
    STORABLE = "storable"


class RetentionPolicy(StrEnum):
    """What happens at ``valid_until``, separate from a customer erasure request."""

    TTL = "ttl"
    KEEP_AS_HISTORY = "keep_as_history"
    LIFECYCLE_BOUND = "lifecycle_bound"


class WriteOp(StrEnum):
    """Domain decisions."""

    CREATE = "create"
    PROMOTE = "promote"
    SUPERSEDE = "supersede"
    DELETE = "delete"
    CLOSE = "close"
    NO_OP = "no_op"
    DEFER = "defer"
    REJECT = "reject"

    def btc_trace_op(self) -> Literal["set", "supersede", "delete"] | None:
        """Project to ``memory_writes[].op``; ``None`` means the trace gets no entry."""
        return {
            WriteOp.CREATE: "set",
            WriteOp.PROMOTE: "set",
            WriteOp.SUPERSEDE: "supersede",
            WriteOp.DELETE: "delete",
        }.get(self)


class CommitStatus(StrEnum):
    """``UNKNOWN`` means the write may or may not have landed: look up the receipt."""

    COMMITTED = "committed"
    CONFLICT = "conflict"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    FAILED = "failed"
    UNKNOWN = "unknown"


class AdmissionDecision(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    DEFER = "defer"


class EventKind(StrEnum):
    TOOL_CONFIRMED = "tool_confirmed"
    TOOL_UNKNOWN = "tool_unknown"
    COMMITMENT = "commitment"
    FOLLOW_UP = "follow_up"
    HANDOFF = "handoff"
    OBJECTION = "objection"
    PREFERENCE_CONFIRMED = "preference_confirmed"
    PREFERENCE_CHANGED = "preference_changed"
    FACT_DISPUTED = "fact_disputed"
    QUOTE_ISSUED = "quote_issued"


class EpisodeStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class SummaryState(StrEnum):
    NONE = "none"
    PROVISIONAL = "provisional"
    FINAL = "final"


class CloseMode(StrEnum):
    EXPLICIT = "explicit"
    HANDOFF = "handoff"
    SPEAKER_CHANGED = "speaker_changed"
    TIMEOUT = "timeout"


class EpisodeOutcome(StrEnum):
    """Fixed by BTC: ``call_brief.schema.json`` → ``last_session.outcome``."""

    HEN_GOI_LAI = "hen_goi_lai"
    CHOT_DON = "chot_don"
    TU_CHOI = "tu_choi"
    CHUYEN_MAY = "chuyen_may"
    KHAC = "khac"


class JourneyStatus(StrEnum):
    """Seven states from ``business_process_spec.md`` §4.2."""

    CONSULTING = "consulting"
    WAITING_DECISION = "waiting_decision"
    CALLBACK_SCHEDULED = "callback_scheduled"
    ORDERING = "ordering"
    ORDERED = "ordered"
    DECLINED = "declined"
    STALE = "stale"


class Provenance(MemoryModel):
    """Where a datum came from, with the turn optional by source kind."""

    source_kind: wire(SourceKind)
    source_session_ref: NonBlank
    source_turn_ref: NonBlank | None = None
    tool_call_ref: NonBlank | None = None
    tool_outcome: wire(ToolOutcome) | None = None
    source_text: str | None = None
    source_system_ref: NonBlank | None = None

    @model_validator(mode="after")
    def require_refs_for_kind(self) -> Self:
        if self.source_kind is SourceKind.CRM_HISTORICAL:
            if self.source_turn_ref is not None:
                raise ValueError(
                    "CRM history has no turn; a turn ref here would be invented")
        elif self.source_turn_ref is None:
            raise ValueError(f"{self.source_kind} requires source_turn_ref")
        if self.source_kind is SourceKind.TOOL_RESULT:
            if self.tool_call_ref is None:
                raise ValueError("a tool result must name the call it came from")
        elif self.tool_outcome is not None:
            raise ValueError("tool_outcome belongs to a tool result, not to speech")
        return self

    @property
    def is_tool_committed(self) -> bool:
        """True only for a tool that reported success. Agent speech never qualifies."""
        return (self.source_kind is SourceKind.TOOL_RESULT
                and self.tool_outcome is ToolOutcome.COMMITTED)


def turn_ordinal(source_turn_ref: str | None) -> int | None:
    """Read an explicit numeric turn label, never digits embedded in opaque IDs."""
    if not source_turn_ref:
        return None
    match = re.fullmatch(r"(?:turn[-_]?|t)?([0-9]+)", source_turn_ref)
    if match is None or len(match[1]) > 19:
        return None
    ordinal = int(match[1])
    return ordinal if ordinal <= 2**63 - 1 else None


class BusinessTime(MemoryModel):
    """Four distinct instants."""

    occurred_at: WireDate
    observed_at: WireDate
    effective_at: WireDate
    recorded_at: WireDateTime | None = None


class ProfileFact(MemoryModel):
    """One durable fact about a verified customer, with history rather than overwrites."""

    fact_id: NonBlank
    customer_ref: NonBlank
    canonical_key: NonBlank
    btc_export_key: NonBlank
    value: JsonValue
    value_type: Literal["integer", "boolean", "string", "object", "date"]
    confirmation_status: wire(ConfirmationStatus)
    lifecycle_status: wire(LifecycleStatus)
    provenance: Provenance
    times: BusinessTime
    valid_until: WireDate | None = None
    resolved_at: WireDate | None = None
    resolution_event_ref: NonBlank | None = None
    revision: int
    supersedes_fact_id: NonBlank | None = None
    superseded_by_fact_id: NonBlank | None = None
    privacy_class: wire(PrivacyClass)
    retention_policy: wire(RetentionPolicy)
    evidence_refs: WireRefs = ()
    write_key: NonBlank
    registry_version: int

    @model_validator(mode="after")
    def validate_record(self) -> Self:
        if self.confirmation_status is ConfirmationStatus.INFERRED:
            raise ValueError("an inferred value is a candidate, never a stored fact")
        if self.privacy_class is PrivacyClass.FORBIDDEN:
            raise ValueError("forbidden data must be rejected before it becomes a fact")
        if self.revision < 1:
            raise ValueError("revision starts at 1")
        if self.resolution_event_ref is not None and self.resolved_at is None:
            raise ValueError("a resolution event needs the date it resolved on")
        return self

    def is_fresh_at(self, call_date: date) -> bool:
        """Freshness is a *question asked at read time*, not a filter applied at select time."""
        if self.resolved_at is not None and self.resolved_at <= call_date:
            return False
        return self.valid_until is None or self.valid_until > call_date

    @property
    def is_usable_as_current(self) -> bool:
        """A disputed fact is retrieved but is not a current value."""
        return (self.lifecycle_status is LifecycleStatus.ACTIVE
                and self.confirmation_status is not ConfirmationStatus.DISPUTED)


class EpisodeEvent(MemoryModel):
    """Something that happened in a session, appended as it happens."""

    event_id: NonBlank
    episode_id: NonBlank
    customer_ref: NonBlank
    seq: int
    kind: wire(EventKind)
    actor_kind: Literal["customer", "agent", "tool", "system"]
    payload: dict[str, JsonValue]
    provenance: Provenance
    times: BusinessTime
    btc_turn_ordinal: int | None = None
    tool_trace_ref: dict[str, JsonValue] | None = None
    evidence_refs: WireRefs = ()
    dedup_key: NonBlank

    @model_validator(mode="after")
    def validate_event(self) -> Self:
        if self.seq < 1:
            raise ValueError("seq starts at 1")
        if self.kind is EventKind.TOOL_CONFIRMED and not self.provenance.is_tool_committed:
            raise ValueError(
                "tool_confirmed requires a tool result that actually committed")
        if self.kind is EventKind.TOOL_UNKNOWN:
            if self.provenance.tool_outcome is not ToolOutcome.UNKNOWN:
                raise ValueError("tool_unknown requires an unknown tool outcome")
        return self


class Episode(MemoryModel):
    """One logical interaction session: a phone call, or one chat session."""

    episode_id: NonBlank
    customer_ref: NonBlank | None
    business_session_ref: NonBlank
    btc_call_ref: NonBlank | None = None
    journey_id: NonBlank | None = None
    channel: Literal["hotline", "chat_fanpage", "zalo_oa", "web_chat", "other"]
    call_date: WireDate
    status: wire(EpisodeStatus)
    summary_state: wire(SummaryState)
    summary_text: str | None = None
    outcome: wire(EpisodeOutcome) | None = None
    unresolved_items: WireStrings = ()
    opened_at: WireDateTime
    closed_at: WireDateTime | None = None
    close_mode: wire(CloseMode) | None = None
    summary_model: str | None = None
    prompt_version: str | None = None

    @model_validator(mode="after")
    def validate_episode(self) -> Self:
        if self.status is EpisodeStatus.OPEN:
            if self.close_mode is not None or self.closed_at is not None:
                raise ValueError("an open episode is not closed")
        elif self.close_mode is None or self.closed_at is None:
            raise ValueError("a closed episode records when and how it closed")
        if self.summary_state is SummaryState.NONE and self.summary_text is not None:
            raise ValueError("summary_state=none contradicts a stored summary")
        if self.summary_state is not SummaryState.NONE and not self.summary_text:
            raise ValueError(f"summary_state={self.summary_state} needs summary text")
        if self.summary_text is not None and not 20 <= len(self.summary_text) <= 800:
            raise ValueError("summary must be 20..800 characters to be reusable in a brief")
        return self


class Journey(MemoryModel):
    """One purchase need spanning several episodes and channels."""

    journey_id: NonBlank
    customer_ref: NonBlank
    need_scope: NonBlank
    status: wire(JourneyStatus)
    episode_ids: WireRefs = ()
    blocker: dict[str, JsonValue] | None = None
    pending_action: str | None = None
    opened_at: WireDate
    last_activity_at: WireDate
    closed_at: WireDate | None = None
    transition_source: NonBlank | None = None


class QuoteHistory(MemoryModel):
    """A price the agent told the customer, with the day it was told."""

    quote_id: NonBlank
    customer_ref: NonBlank
    episode_id: NonBlank
    sku: NonBlank
    variant_sku: NonBlank | None = None
    price_quoted_vnd: int
    promo_code: NonBlank | None = None
    promo_conditions: dict[str, JsonValue] = {}
    quoted_on: WireDate
    source_tool_trace: dict[str, JsonValue]
    delivery_evidence: dict[str, JsonValue]

    @model_validator(mode="after")
    def validate_quote(self) -> Self:
        if self.price_quoted_vnd < 0:
            raise ValueError("a quoted price is a nonnegative integer VND")
        for field in ("turn_ref", "source_text"):
            if field not in self.delivery_evidence:
                raise ValueError(
                    f"delivery_evidence needs {field}: a tool lookup is not a quote")
        return self


class CommerceReference(MemoryModel):
    """A pointer to commerce state, never a copy of it."""

    ref_id: NonBlank
    customer_ref: NonBlank
    ref_kind: Literal["order", "callback", "support_request"]
    external_id: NonBlank
    result_state: wire(ToolOutcome)
    lifecycle_state: str | None = None
    variant_sku: NonBlank | None = None
    size: JsonValue = None
    color: NonBlank | None = None
    source_episode_id: NonBlank
    provenance: Provenance
    observed_at: WireDate


class MemoryCandidate(MemoryModel):
    """A proposal."""

    candidate_id: NonBlank
    target: Literal["profile_fact", "episode_event", "quote", "commerce_ref",
                    "journey_update", "episode_close"]
    canonical_key: NonBlank | None = None
    value: JsonValue = None
    proposed_confirmation: Literal[ConfirmationStatus.INFERRED, ConfirmationStatus.STATED]
    provenance: Provenance
    times: BusinessTime
    actor_kind: Literal["customer", "agent", "tool", "system"]
    event_kind: wire(EventKind) | None = None
    payload: dict[str, JsonValue] = {}

    @model_validator(mode="after")
    def validate_candidate(self) -> Self:
        if self.target == "profile_fact" and self.canonical_key is None:
            raise ValueError("a profile candidate needs a canonical key")
        if self.target == "episode_event" and self.event_kind is None:
            raise ValueError("an event candidate needs an event kind")
        if self.provenance.source_kind is SourceKind.AGENT_CLAIM:
            if self.target == "profile_fact":
                raise ValueError(
                    "the agent's own words do not establish a fact about the customer")
        return self


class AdmissionResult(MemoryModel):
    """What admission decided, and why. A rejection is a normal outcome, not an error."""

    candidate_id: NonBlank
    decision: wire(AdmissionDecision)
    reason_code: NonBlank | None = None
    customer_ref: NonBlank | None = None
    write_key: NonBlank | None = None
    confirmation_status: wire(ConfirmationStatus) | None = None

    @model_validator(mode="after")
    def validate_result(self) -> Self:
        if self.decision is AdmissionDecision.ACCEPT:
            if not (self.customer_ref and self.write_key and self.confirmation_status):
                raise ValueError(
                    "an accepted candidate carries a verified subject, a write key "
                    "and a confirmation status")
            if self.confirmation_status is ConfirmationStatus.INFERRED:
                raise ValueError("inferred values are never accepted into memory")
        elif self.reason_code is None:
            raise ValueError(f"a {self.decision} decision must say why")
        elif self.customer_ref is not None:
            raise ValueError("a rejected or deferred candidate is not attributed to a subject")
        return self


class WriteReceipt(MemoryModel):
    """Proof of what a write did, and the only thing a BTC trace entry may be built from."""

    operation_id: NonBlank
    write_key: NonBlank | None
    customer_ref: NonBlank | None
    op: wire(WriteOp)
    commit_status: wire(CommitStatus)
    record_id: NonBlank | None = None
    revision: int | None = None
    superseded_id: NonBlank | None = None
    reason_code: NonBlank | None = None

    @model_validator(mode="after")
    def validate_receipt(self) -> Self:
        if self.commit_status is CommitStatus.COMMITTED:
            if self.op in (WriteOp.NO_OP, WriteOp.DEFER, WriteOp.REJECT):
                raise ValueError(f"{self.op} cannot report a commit")
            if self.record_id is None or self.revision is None:
                raise ValueError("a commit identifies the record and its revision")
            if self.op is WriteOp.SUPERSEDE and self.superseded_id is None:
                raise ValueError("a supersede names the record it replaced")
        return self

    @property
    def emits_trace_entry(self) -> bool:
        """Only a committed write appears in ``memory_writes``."""
        return (self.commit_status is CommitStatus.COMMITTED
                and self.op.btc_trace_op() is not None)
