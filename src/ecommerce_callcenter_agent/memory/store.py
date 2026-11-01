"""The storage contract: what a memory store must do, with no SQL and no engine in sight.

Written as a Protocol so the services above it can be built and tested before any database
exists, and so a second implementation can be measured against the same tests. The SQLite
implementation lands in ``sqlite_store.py``.

Three properties the contract states rather than assumes:

* **Reads name their subject and their business day.** There is no "read everything" call.
  A query without a verified ``customer_ref`` cannot be expressed, which is how the
  shared-phone rule becomes a type error instead of a review comment.
* **Freshness is not a filter.** ``load_profile`` returns stale rows and the caller classifies
  them. A store that dropped them would leave nothing to build ``stale_warnings`` or
  ``must_not_ask`` from — the defect this contract exists to prevent.
* **Writes return receipts, including for the ambiguous case.** A client timeout proves
  nothing, so the contract has ``receipt_for`` to ask afterwards what actually happened.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, runtime_checkable

from ecommerce_callcenter_agent.memory.models import (
    CommerceReference, Episode, EpisodeEvent, Journey, LifecycleStatus, ProfileFact,
    QuoteHistory, WriteOp, WriteReceipt,
)


class MemoryStoreError(RuntimeError):
    """A storage fault. Domain outcomes are receipts, not exceptions."""


class SchemaVersionError(MemoryStoreError):
    """The database schema is not one this build supports. Fail fast rather than guess."""


class ConcurrencyConflict(MemoryStoreError):
    """Another writer moved the revision. The caller re-reads and reconciles again."""


@dataclass(frozen=True)
class ProfileQuery:
    """Which facts to load for one verified customer on one business day.

    ``include_lifecycle`` defaults to active **and** stale, because the read path needs stale
    rows in order to warn about them. ``superseded`` and ``deleted`` are opt-in and are for
    audit or history views, never for building a current answer.
    """

    customer_ref: str
    call_date: date
    canonical_keys: frozenset[str] | None = None
    include_lifecycle: frozenset[LifecycleStatus] = field(
        default_factory=lambda: frozenset({LifecycleStatus.ACTIVE, LifecycleStatus.STALE}))
    row_cap: int = 100

    def __post_init__(self) -> None:
        if not self.customer_ref.strip():
            raise ValueError("a profile query needs a verified customer_ref")
        if LifecycleStatus.DELETED in self.include_lifecycle:
            raise ValueError(
                "deleted facts are never loaded; erasure means the value is gone, "
                "not that it needs a flag at read time")
        if self.row_cap < 1:
            raise ValueError("row_cap must be positive")


@dataclass(frozen=True)
class EpisodeQuery:
    """Recent episodes for one customer, newest first."""

    customer_ref: str
    limit: int = 3
    include_open: bool = True
    event_kinds: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if not self.customer_ref.strip():
            raise ValueError("an episode query needs a verified customer_ref")
        if self.limit < 1:
            raise ValueError("limit must be positive")


@dataclass(frozen=True)
class WriteCommand:
    """One reconciled decision, ready to persist.

    The store does not decide ``op``: reconciliation already did, against the revision it
    read. ``expected_revision`` carries that read forward so the store can refuse a write
    whose premise has changed instead of silently overwriting.
    """

    operation_id: str
    op: WriteOp
    customer_ref: str
    write_key: str | None = None
    profile_fact: ProfileFact | None = None
    episode: Episode | None = None
    event: EpisodeEvent | None = None
    journey: Journey | None = None
    quote: QuoteHistory | None = None
    commerce_ref: CommerceReference | None = None
    expected_revision: int | None = None
    supersedes_fact_id: str | None = None
    evidence: tuple[dict, ...] = ()
    btc_call_ref: str | None = None
    btc_turn_ordinal: int | None = None

    def __post_init__(self) -> None:
        if not self.operation_id.strip():
            raise ValueError("every write carries an operation_id so its receipt is findable")
        if self.op in (WriteOp.NO_OP, WriteOp.DEFER, WriteOp.REJECT):
            raise ValueError(
                f"{self.op} is a decision not to write; it never reaches the store")
        if self.op is WriteOp.SUPERSEDE and self.supersedes_fact_id is None:
            raise ValueError("a supersede names the fact it replaces")
        payloads = [p for p in (self.profile_fact, self.episode, self.event, self.journey,
                                self.quote, self.commerce_ref) if p is not None]
        if len(payloads) != 1:
            raise ValueError("a write command carries exactly one record")


@runtime_checkable
class MemoryStore(Protocol):
    """Durable storage for long-term memory."""

    # ------------------------------------------------------------------ lifecycle
    def migrate(self) -> int:
        """Bring the database to the schema version this build needs; return that version."""

    def schema_version(self) -> int:
        ...

    def close(self) -> None:
        ...

    # ------------------------------------------------------------------ writes
    def apply(self, command: WriteCommand) -> WriteReceipt:
        """Persist one command atomically and return what happened.

        Must be safe to call twice with the same ``write_key``: the second call reports the
        first result rather than writing again. Raises only on storage faults; a conflict or
        a refusal comes back as a receipt.
        """

    def receipt_for(self, operation_id: str) -> WriteReceipt | None:
        """Look up a past operation, for the case where the caller never saw its answer."""

    # ------------------------------------------------------------------ reads
    def load_profile(self, query: ProfileQuery) -> tuple[ProfileFact, ...]:
        """Facts for one customer. Includes stale rows; the caller classifies them."""

    def load_fact_history(self, customer_ref: str,
                          canonical_key: str) -> tuple[ProfileFact, ...]:
        """Every revision of one key, oldest first, for audit and for explaining a value."""

    def load_episodes(self, query: EpisodeQuery) -> tuple[Episode, ...]:
        ...

    def load_episode_by_session(self, business_session_ref: str) -> Episode | None:
        """The episode for one session. ``None`` when identity never resolved.

        One session is one episode, so this is a lookup rather than a search; a session
        without a verified subject has no episode at all, only an orphan record.
        """

    def load_events(self, episode_ids: tuple[str, ...]) -> tuple[EpisodeEvent, ...]:
        ...

    def next_event_seq(self, episode_id: str) -> int:
        """The next ordinal for an episode's event log.

        Deliberately not held under the write lock: two writers may read the same number and
        the unique index on ``(episode_id, seq)`` refuses the second, which the caller
        retries. Serialising every append behind one sequence costs more than the ordering is
        worth.
        """

    def record_orphan(self, business_session_ref: str, *, channel: str, call_date: str,
                      identity_status_final: str, candidate_count: int,
                      turn_count: int) -> None:
        """Record that a session ended with no identified caller, and nothing about them."""

    def load_orphan(self, business_session_ref: str) -> dict | None:
        ...

    def load_journeys(self, customer_ref: str,
                      open_only: bool = True) -> tuple[Journey, ...]:
        ...

    def load_quotes(self, customer_ref: str) -> tuple[QuoteHistory, ...]:
        ...

    def load_commerce_refs(self, customer_ref: str) -> tuple[CommerceReference, ...]:
        ...

    def load_write_projections(self, operation_ids: tuple[str, ...]) -> tuple[dict, ...]:
        """Rows carrying what a BTC trace entry needs, for committed writes only.

        The trace records what memory holds, so a conflict or a refusal must not appear in
        it. The locator and the turn ordinal come back separate, to be joined into
        ``"call_1#turn3"`` exactly once at projection time.
        """

    def find_operations(self, prefix: str) -> tuple[str, ...]:
        """Committed operation ids under a prefix, for a caller that derived them itself."""

    def count_prior_sessions(self, customer_ref: str) -> int:
        """Distinct prior logical sessions, for ``CallBrief.n_previous_sessions``.

        Counts sessions, not events and not BTC call locators; a caller that counted events
        would report a number no field in the schema asks for.
        """

    # ------------------------------------------------------------------ erasure
    def sessions_for(self, customer_ref: str) -> tuple[str, ...]:
        """This customer's session references, read before an erasure removes them.

        The caller needs them to clear what this store does not own: the session's PII vault
        and its graph checkpoint.
        """

    def erasure_report(self, customer_ref: str) -> dict[str, int]:
        """Rows still attributable to this customer, per table.

        The proof an erasure asks for. Counts rather than rows, so verifying an erasure does
        not reproduce the data whose absence it verifies.
        """

    def erase_customer(self, customer_ref: str, reason: str) -> WriteReceipt:
        """Remove a customer's memory and record that it happened.

        Covers the rows this store owns. It does not and cannot prove physical erasure from
        WAL, backups, derived indexes or the CRM seed; that boundary is documented in
        ``docs/DESIGN_MEMORY_SCHEMA.md`` §8 and belongs to whoever owns those systems.
        """
