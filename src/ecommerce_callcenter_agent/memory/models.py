"""Typed domain records for long-term memory. No storage, no policy, no I/O.

Validation here establishes *shape*, exactly as `agent/contracts.py` does for the agent
boundary: it does not establish that a fact may be written, that the caller owns the subject,
or that the privacy rules allow it. Those are `policy` and `admission` decisions, and keeping
them out of the models is what lets a reader trust that constructing a record proves nothing.

Three invariants are encoded in types rather than left to prose, because every one of them was
a real defect in the first design review:

* **Two independent state axes.** ``confirmation_status`` says how far the customer went;
  ``lifecycle_status`` says whether the row still represents the key. A ``confirmed`` fact can
  be ``stale``. Collapsing them loses one of the two.
* **Provenance varies by source.** CRM history has a session but no turn. A model that demands
  ``source_turn_ref`` from every source forces callers to invent one.
* **Candidates are not records.** ``MemoryCandidate`` cannot carry ``customer_ref`` or
  ``write_key``: the admission layer supplies them from verified context. A candidate that
  could name its own subject is a candidate that could claim someone else's memory.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import (
    BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator,
)
from typing_extensions import Annotated

NonBlank = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]

def wire(annotation):
    """A field that also accepts its JSON wire form, under a strict model config.

    Used for enums and for dates: ``model_dump(mode="json")`` renders both as strings, so a
    strict model would refuse to read back what it just wrote. Numbers, booleans and strings
    stay strict, because coercion there is what turns a quoted price into a wrong claim.
    """
    return Annotated[annotation, Field(strict=False)]


#: Date and timestamp fields: ISO strings are their unambiguous wire form.
WireDate = wire(date)
WireDateTime = wire(datetime)

#: Immutable sequences. Records stay hashable and cannot be mutated in place by a caller,
#: but JSON renders them as lists, so the wire form has to be acceptable on the way back in.
WireRefs = wire(tuple[NonBlank, ...])
WireStrings = wire(tuple[str, ...])


class MemoryModel(BaseModel):
    """Reject coercion and undeclared fields, matching `contracts.ContractModel`."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


# --------------------------------------------------------------------------- enums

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
    """Domain decisions. Wider than the three BTC trace ops on purpose.

    ``PROMOTE`` exists because a confirmation of an already-stored value changes the record
    without replacing the value, so it is neither a create nor a supersede. It projects to the
    BTC ``set`` op; ``NO_OP``, ``DEFER`` and ``REJECT`` project to no trace entry at all.

    ``CLOSE`` ends an episode: not a ``SUPERSEDE``, which must name the fact it replaces, and
    not a ``CREATE``, which left the ledger saying one call was created twice and never ended.
    """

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


# --------------------------------------------------------------------------- provenance

class Provenance(MemoryModel):
    """Where a datum came from, with the turn optional by source kind.

    ``crm.get_customer`` returns ``sessions[]`` carrying a ``session_id`` and no turn, so
    requiring ``source_turn_ref`` everywhere would force a fabricated value. A tool result
    instead must name the call it came from, or its outcome cannot be checked later.
    """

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
    """The turn number inside a reference like ``turn3``, or ``None``.

    The trace assembles ``call_1#turn3`` from this number, so a guess here points a grader at
    the wrong turn. Returning ``None`` when the reference is not in that shape is the honest
    answer: ``crm_historical`` has no turn at all.
    """
    if not source_turn_ref:
        return None
    digits = "".join(char for char in source_turn_ref if char.isdigit())
    return int(digits) if digits else None


class BusinessTime(MemoryModel):
    """Four distinct instants. ``recorded_at`` is for audit and never drives a decision.

    Business questions ("is this still valid?", "should we ask again?") compare against the
    request's ``call_date``, so replaying a 2026-10-15 scenario answers the same way whatever
    today happens to be.
    """

    occurred_at: WireDate
    observed_at: WireDate
    effective_at: WireDate
    recorded_at: WireDateTime | None = None


# --------------------------------------------------------------------------- records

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
        """Freshness is a *question asked at read time*, not a filter applied at select time.

        Nothing here removes a row. A caller that drops stale rows in its WHERE clause also
        drops the rows that ``stale_warnings`` and ``must_not_ask`` are built from, which is
        why this is a predicate the projection step applies after retrieval.
        """
        if self.resolved_at is not None and self.resolved_at <= call_date:
            return False
        return self.valid_until is None or self.valid_until > call_date

    @property
    def is_usable_as_current(self) -> bool:
        """A disputed fact is retrieved but is not a current value.

        The customer denied it without replacing it, so using it would contradict them and
        hiding it would invite the same question again as if nothing had been said.
        """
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
    """One logical interaction session: a phone call, or one chat session.

    ``btc_call_ref`` is a trace locator, not the session identity. In the public BTC samples
    each call lands on its own day so the two coincide, but a chat session can span days and
    the hidden set is not visible, so the identifiers stay separate.
    """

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
            # HandoffBrief.conversation_summary is bounded, and reusing this text is the
            # point of storing it.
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
    """A price the agent told the customer, with the day it was told.

    ``delivery_evidence`` is required. Calling ``pricing.get_quote`` is not quoting: the BTC
    slot is ``price_quoted_vnd``, the price the customer heard, and a lookup the agent never
    voiced would let ``facts_used`` claim a fact the customer was never told.
    """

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


# --------------------------------------------------------------------------- candidate

class MemoryCandidate(MemoryModel):
    """A proposal. Deliberately unable to name its own subject or its own write key.

    ``customer_ref`` and ``write_key`` are absent by design, not by omission: the admission
    layer fills them from a verified execution context. An extractor — least of all one driven
    by a model reading customer text — must not be able to address another customer's memory.
    """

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
            # Rejection often happens before a subject is known; attributing it to a customer
            # would put a per-customer row where there is no verified customer.
            raise ValueError("a rejected or deferred candidate is not attributed to a subject")
        return self


class WriteReceipt(MemoryModel):
    """Proof of what a write did, and the only thing a BTC trace entry may be built from.

    ``operation_id`` is the handle for the ambiguous case: a client timeout proves nothing
    about whether the transaction committed, so the caller looks the receipt up rather than
    retrying blind.
    """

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
