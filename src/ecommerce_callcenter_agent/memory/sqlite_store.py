"""SQLite implementation of :class:`~.store.MemoryStore`.

Durability is the whole point of this module, so the connection settings are not incidental:

* ``journal_mode=WAL`` lets a reader run while a writer commits. SQLite still allows only one
  writer at a time, and WAL does not work on a network filesystem, which is why the project
  scopes this to one host.
* ``foreign_keys=ON`` **per connection**. The pragma is not a property of the database file:
  a connection that forgets it turns every ``REFERENCES`` clause in the schema into a comment.
* ``BEGIN IMMEDIATE`` for writes. A deferred transaction takes its write lock on the first
  write statement and can fail there instead of at the start, which surfaces as a sporadic
  "database is locked" rather than an honest wait.
* No network and no model call inside an open transaction: the writer holds the only write
  lock, so a slow call inside it blocks every other write.

Idempotency has two different keys because the questions are different. ``write_key`` asks
"has this content already been written?" and is derived from the turn and the value.
``operation_id`` asks "did my call land?" and is how a caller recovers after a timeout, which
proves nothing about whether the transaction committed.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from ecommerce_callcenter_agent.memory.models import (
    BusinessTime, CommerceReference, CommitStatus, Episode, EpisodeEvent, Journey,
    LifecycleStatus, ProfileFact, Provenance, QuoteHistory, WriteOp, WriteReceipt,
)
from ecommerce_callcenter_agent.memory.store import (
    ConcurrencyConflict, EpisodeQuery, MemoryStoreError, ProfileQuery, SchemaVersionError,
    WriteCommand,
)

#: The schema version this build understands. A database ahead of it is not opened: a newer
#: writer may have added a constraint this code does not know how to satisfy.
SUPPORTED_SCHEMA_VERSION = 3

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

#: Long enough to outlast a normal write, short enough to surface a real stall. Writes hold
#: the lock only for the duration of a few statements, so a wait beyond this is a defect.
DEFAULT_BUSY_TIMEOUT_MS = 5_000

_PROVENANCE_COLUMNS = ("source_kind", "source_session_ref", "source_turn_ref",
                       "tool_call_ref", "tool_outcome", "source_text", "source_system_ref")
_TIME_COLUMNS = ("occurred_at", "observed_at", "effective_at", "recorded_at")


def _iso(value: date | datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _provenance_values(provenance: Provenance) -> tuple[Any, ...]:
    data = provenance.model_dump(mode="json")
    return tuple(data.get(column) for column in _PROVENANCE_COLUMNS)


def _times_values(times: BusinessTime) -> tuple[Any, ...]:
    data = times.model_dump(mode="json")
    return tuple(data.get(column) for column in _TIME_COLUMNS)


def _provenance_from_row(row: sqlite3.Row) -> Provenance:
    return Provenance.model_validate({c: row[c] for c in _PROVENANCE_COLUMNS})


def _times_from_row(row: sqlite3.Row) -> BusinessTime:
    return BusinessTime.model_validate({c: row[c] for c in _TIME_COLUMNS})


class SqliteMemoryStore:
    """A memory store backed by one SQLite file.

    Not thread-safe by design: one instance owns one connection. Concurrency between writers
    is exercised with separate instances, which is also how it will happen in production.
    """

    def __init__(self, path: str | Path, *,
                 busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS) -> None:
        self._path = Path(path)
        if self._path.parent and str(self._path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            self._path, isolation_level=None, timeout=busy_timeout_ms / 1000)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout = {int(busy_timeout_ms)}")
        # Per connection, not per database: without this the schema's REFERENCES are inert.
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(self._path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")

    # ------------------------------------------------------------------ lifecycle

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SqliteMemoryStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def schema_version(self) -> int:
        row = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if row is None:
            return 0
        applied = self._conn.execute(
            "SELECT max(version) AS v FROM schema_migrations").fetchone()
        return applied["v"] or 0

    def migrate(self) -> int:
        """Apply pending migrations forward-only, each in its own transaction.

        Refuses a database newer than this build rather than guessing. Rolling back a schema
        is not attempted: a reversed migration would have to invent values for columns it
        dropped, so recovery is restore-from-backup, and the version check is what makes that
        situation visible instead of silently corrupting rows.
        """
        current = self.schema_version()
        if current > SUPPORTED_SCHEMA_VERSION:
            raise SchemaVersionError(
                f"database is at schema {current}, this build supports "
                f"{SUPPORTED_SCHEMA_VERSION}; upgrade the code or restore a backup")
        for version, script in self._pending(current):
            # The transaction lives inside the script rather than around it:
            # ``executescript`` commits whatever is pending before it starts, so a
            # transaction opened outside it would already be closed by the time the first
            # CREATE ran, and a migration that failed halfway would leave half a schema.
            stamp = datetime.now().isoformat(timespec="seconds")
            self._conn.executescript("\n".join([
                "BEGIN IMMEDIATE;",
                script,
                "INSERT INTO schema_migrations (version, applied_at) VALUES "
                f"({version:d}, '{stamp}');",
                "COMMIT;",
            ]))
        return self.schema_version()

    def _pending(self, current: int) -> list[tuple[int, str]]:
        scripts = []
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            try:
                version = int(path.name.split("_", 1)[0])
            except ValueError as error:
                raise MemoryStoreError(
                    f"migration {path.name} must start with a version number") from error
            if version > current:
                scripts.append((version, path.read_text(encoding="utf-8")))
        return scripts

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        """One write, one transaction, taken immediately.

        Any exception rolls the whole thing back, which is what makes a fact and its evidence
        land together or not at all. The COMMIT is inside the ``try`` because it can fail on
        its own: a deferred foreign key is checked there and nowhere earlier, so a commit left
        outside would raise with the transaction still open.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ writes

    def apply(self, command: WriteCommand) -> WriteReceipt:
        """Persist one command, or report why nothing was written.

        Replay is answered before anything is attempted, in two steps that mean different
        things: the same ``operation_id`` returns the original receipt verbatim, while the
        same ``write_key`` under a new operation reports a no-op against the existing record.
        """
        existing = self.receipt_for(command.operation_id)
        if existing is not None:
            return existing
        if command.write_key:
            duplicate = self._fact_by_write_key(command.write_key)
            if duplicate is not None:
                return self._record_receipt(WriteReceipt(
                    operation_id=command.operation_id, write_key=command.write_key,
                    customer_ref=command.customer_ref, op=WriteOp.CREATE,
                    commit_status=CommitStatus.REJECTED, reason_code="duplicate_write_key",
                ), command)
        try:
            with self._write_transaction():
                receipt = self._apply_within_transaction(command)
                self._insert_ledger(receipt, command)
        except ConcurrencyConflict:
            return self._record_receipt(WriteReceipt(
                operation_id=command.operation_id, write_key=command.write_key,
                customer_ref=command.customer_ref, op=command.op,
                commit_status=CommitStatus.CONFLICT, reason_code="revision_moved",
            ), command)
        except sqlite3.IntegrityError as error:
            return self._record_receipt(WriteReceipt(
                operation_id=command.operation_id, write_key=command.write_key,
                customer_ref=command.customer_ref, op=command.op,
                commit_status=CommitStatus.REJECTED,
                reason_code=_integrity_reason(error),
            ), command)
        return receipt

    def _apply_within_transaction(self, command: WriteCommand) -> WriteReceipt:
        for evidence in command.evidence:
            self._insert_evidence(evidence)
        if command.profile_fact is not None:
            return self._apply_profile(command)
        if command.episode is not None:
            return self._apply_episode(command)
        if command.event is not None:
            return self._apply_event(command)
        if command.journey is not None:
            return self._apply_journey(command)
        if command.quote is not None:
            return self._apply_quote(command)
        if command.commerce_ref is not None:
            return self._apply_commerce_ref(command)
        raise MemoryStoreError("write command carried no record")

    def _apply_profile(self, command: WriteCommand) -> WriteReceipt:
        fact = command.profile_fact
        assert fact is not None
        if command.op is WriteOp.DELETE:
            return self._delete_fact(command, fact)
        if command.op in (WriteOp.SUPERSEDE, WriteOp.PROMOTE):
            self._retire_previous(command)
        self._insert_fact(fact)
        for evidence_id in fact.evidence_refs:
            self._conn.execute(
                "INSERT INTO fact_evidence (fact_id, evidence_id) VALUES (?, ?)",
                (fact.fact_id, evidence_id))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=fact.fact_id,
            revision=fact.revision, superseded_id=command.supersedes_fact_id)

    def _retire_previous(self, command: WriteCommand) -> None:
        """Close the previous revision, refusing if someone else moved it first.

        The compare-and-set is the whole mechanism: two channels editing the same key must not
        both win, and the loser needs to know its premise changed so it can re-read rather
        than overwrite blindly.
        """
        previous_id = command.supersedes_fact_id
        if previous_id is None:
            raise MemoryStoreError(f"{command.op} must name the revision it replaces")
        cursor = self._conn.execute(
            "UPDATE profile_fact SET lifecycle_status = ?, superseded_by_fact_id = ? "
            "WHERE fact_id = ? AND lifecycle_status IN ('active','stale')"
            + (" AND revision = ?" if command.expected_revision is not None else ""),
            ((LifecycleStatus.SUPERSEDED.value, command.profile_fact.fact_id, previous_id)
             + ((command.expected_revision,) if command.expected_revision is not None else ())))
        if cursor.rowcount != 1:
            raise ConcurrencyConflict(
                f"fact {previous_id} is no longer at the revision this write read")

    def _delete_fact(self, command: WriteCommand, fact: ProfileFact) -> WriteReceipt:
        cursor = self._conn.execute(
            "UPDATE profile_fact SET lifecycle_status = 'deleted', value_json = 'null', "
            "source_text = NULL WHERE fact_id = ?", (fact.fact_id,))
        if cursor.rowcount != 1:
            raise ConcurrencyConflict(f"fact {fact.fact_id} is not present to delete")
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=WriteOp.DELETE,
            commit_status=CommitStatus.COMMITTED, record_id=fact.fact_id,
            revision=fact.revision)

    def _insert_fact(self, fact: ProfileFact) -> None:
        self._conn.execute(
            f"""INSERT INTO profile_fact (
                   fact_id, customer_ref, canonical_key, btc_export_key, value_json,
                   value_type, confirmation_status, lifecycle_status,
                   {", ".join(_PROVENANCE_COLUMNS)}, {", ".join(_TIME_COLUMNS)},
                   valid_until, resolved_at, resolution_event_ref, revision,
                   supersedes_fact_id, superseded_by_fact_id, privacy_class,
                   retention_policy, write_key, registry_version)
               VALUES ({", ".join("?" * 29)})""",
            (fact.fact_id, fact.customer_ref, fact.canonical_key, fact.btc_export_key,
             json.dumps(fact.value, ensure_ascii=False), fact.value_type,
             fact.confirmation_status.value, fact.lifecycle_status.value)
            + _provenance_values(fact.provenance) + _times_values(fact.times)
            + (_iso(fact.valid_until), _iso(fact.resolved_at), fact.resolution_event_ref,
               fact.revision, fact.supersedes_fact_id, fact.superseded_by_fact_id,
               fact.privacy_class.value, fact.retention_policy.value, fact.write_key,
               fact.registry_version))

    def _apply_episode(self, command: WriteCommand) -> WriteReceipt:
        episode = command.episode
        assert episode is not None
        self._conn.execute(
            """INSERT INTO episode (
                   episode_id, customer_ref, business_session_ref, btc_call_ref, journey_id,
                   channel, call_date, status, summary_state, summary_text, outcome,
                   unresolved_json, opened_at, closed_at, close_mode, summary_model,
                   prompt_version)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(episode_id) DO UPDATE SET
                   customer_ref = excluded.customer_ref,
                   journey_id = excluded.journey_id,
                   status = excluded.status,
                   summary_state = excluded.summary_state,
                   summary_text = excluded.summary_text,
                   outcome = excluded.outcome,
                   unresolved_json = excluded.unresolved_json,
                   closed_at = excluded.closed_at,
                   close_mode = excluded.close_mode,
                   summary_model = excluded.summary_model,
                   prompt_version = excluded.prompt_version""",
            (episode.episode_id, episode.customer_ref, episode.business_session_ref,
             episode.btc_call_ref, episode.journey_id, episode.channel,
             _iso(episode.call_date), episode.status.value, episode.summary_state.value,
             episode.summary_text, episode.outcome.value if episode.outcome else None,
             json.dumps(list(episode.unresolved_items), ensure_ascii=False),
             _iso(episode.opened_at), _iso(episode.closed_at),
             episode.close_mode.value if episode.close_mode else None,
             episode.summary_model, episode.prompt_version))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=episode.episode_id, revision=1)

    def _apply_event(self, command: WriteCommand) -> WriteReceipt:
        event = command.event
        assert event is not None
        self._conn.execute(
            f"""INSERT INTO episode_event (
                   event_id, episode_id, customer_ref, seq, kind, actor_kind, payload_json,
                   btc_turn_ordinal, tool_trace_json, dedup_key,
                   {", ".join(_PROVENANCE_COLUMNS)}, {", ".join(_TIME_COLUMNS)})
               VALUES ({", ".join("?" * 21)})""",
            (event.event_id, event.episode_id, event.customer_ref, event.seq,
             event.kind.value, event.actor_kind,
             json.dumps(event.payload, ensure_ascii=False), event.btc_turn_ordinal,
             json.dumps(event.tool_trace_ref, ensure_ascii=False)
             if event.tool_trace_ref else None, event.dedup_key)
            + _provenance_values(event.provenance) + _times_values(event.times))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=event.event_id, revision=1)

    def _apply_journey(self, command: WriteCommand) -> WriteReceipt:
        journey = command.journey
        assert journey is not None
        self._conn.execute(
            """INSERT INTO journey (
                   journey_id, customer_ref, need_scope, status, blocker_json,
                   pending_action, opened_at, last_activity_at, closed_at, transition_source)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(journey_id) DO UPDATE SET
                   status = excluded.status,
                   blocker_json = excluded.blocker_json,
                   pending_action = excluded.pending_action,
                   last_activity_at = excluded.last_activity_at,
                   closed_at = excluded.closed_at,
                   transition_source = excluded.transition_source""",
            (journey.journey_id, journey.customer_ref, journey.need_scope,
             journey.status.value,
             json.dumps(journey.blocker, ensure_ascii=False) if journey.blocker else None,
             journey.pending_action, _iso(journey.opened_at), _iso(journey.last_activity_at),
             _iso(journey.closed_at), journey.transition_source))
        for episode_id in journey.episode_ids:
            self._conn.execute(
                "INSERT OR IGNORE INTO journey_episode (journey_id, episode_id) VALUES (?, ?)",
                (journey.journey_id, episode_id))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=journey.journey_id, revision=1)

    def _apply_quote(self, command: WriteCommand) -> WriteReceipt:
        quote = command.quote
        assert quote is not None
        self._conn.execute(
            """INSERT INTO quote_history (
                   quote_id, customer_ref, episode_id, sku, variant_sku, price_quoted_vnd,
                   promo_code, promo_conditions_json, quoted_on, source_tool_trace_json,
                   delivery_evidence_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (quote.quote_id, quote.customer_ref, quote.episode_id, quote.sku,
             quote.variant_sku, quote.price_quoted_vnd, quote.promo_code,
             json.dumps(quote.promo_conditions, ensure_ascii=False), _iso(quote.quoted_on),
             json.dumps(quote.source_tool_trace, ensure_ascii=False),
             json.dumps(quote.delivery_evidence, ensure_ascii=False)))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=quote.quote_id, revision=1)

    def _apply_commerce_ref(self, command: WriteCommand) -> WriteReceipt:
        ref = command.commerce_ref
        assert ref is not None
        self._conn.execute(
            f"""INSERT INTO commerce_reference (
                   ref_id, customer_ref, ref_kind, external_id, result_state,
                   lifecycle_state, variant_sku, size_json, color, source_episode_id,
                   {", ".join(_PROVENANCE_COLUMNS)}, observed_at)
               VALUES ({", ".join("?" * 18)})
               ON CONFLICT(ref_kind, external_id) DO UPDATE SET
                   result_state = excluded.result_state,
                   lifecycle_state = excluded.lifecycle_state,
                   observed_at = excluded.observed_at""",
            (ref.ref_id, ref.customer_ref, ref.ref_kind, ref.external_id,
             ref.result_state.value, ref.lifecycle_state, ref.variant_sku,
             json.dumps(ref.size, ensure_ascii=False), ref.color, ref.source_episode_id)
            + _provenance_values(ref.provenance) + (_iso(ref.observed_at),))
        return WriteReceipt(
            operation_id=command.operation_id, write_key=command.write_key,
            customer_ref=command.customer_ref, op=command.op,
            commit_status=CommitStatus.COMMITTED, record_id=ref.ref_id, revision=1)

    def _insert_evidence(self, evidence: dict) -> None:
        self._conn.execute(
            """INSERT OR IGNORE INTO evidence_ref (
                   evidence_id, source_system, source_session_ref, source_turn_ref,
                   tool_call_ref, quote, verification_status, retention_class, recorded_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (evidence["evidence_id"], evidence["source_system"],
             evidence.get("source_session_ref"), evidence.get("source_turn_ref"),
             evidence.get("tool_call_ref"), evidence.get("quote"),
             evidence.get("verification_status", "verified"),
             evidence.get("retention_class", "standard"),
             evidence.get("recorded_at") or datetime.now().isoformat(timespec="seconds")))

    def _insert_ledger(self, receipt: WriteReceipt, command: WriteCommand) -> None:
        self._conn.execute(
            """INSERT INTO operation_ledger (
                   operation_id, write_key, customer_ref, op, commit_status, record_id,
                   revision, superseded_id, reason_code, btc_call_ref, btc_turn_ordinal,
                   authorized_actor, recorded_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (receipt.operation_id, receipt.write_key, receipt.customer_ref,
             receipt.op.value, receipt.commit_status.value, receipt.record_id,
             receipt.revision, receipt.superseded_id, receipt.reason_code,
             command.btc_call_ref, command.btc_turn_ordinal, "harness",
             datetime.now().isoformat(timespec="seconds")))

    def _record_receipt(self, receipt: WriteReceipt,
                        command: WriteCommand) -> WriteReceipt:
        """Store a refusal so a retry gets the same answer instead of trying again."""
        with self._write_transaction():
            self._insert_ledger(receipt, command)
        return receipt

    def receipt_for(self, operation_id: str) -> WriteReceipt | None:
        row = self._conn.execute(
            "SELECT * FROM operation_ledger WHERE operation_id = ?", (operation_id,)
        ).fetchone()
        if row is None:
            return None
        return WriteReceipt(
            operation_id=row["operation_id"], write_key=row["write_key"],
            customer_ref=row["customer_ref"], op=row["op"],
            commit_status=row["commit_status"], record_id=row["record_id"],
            revision=row["revision"], superseded_id=row["superseded_id"],
            reason_code=row["reason_code"])

    def next_event_seq(self, episode_id: str) -> int:
        """The next ordinal for this episode's event log.

        Read outside the write transaction, so two writers appending to one episode can
        compute the same number. The unique index on ``(episode_id, seq)`` is what stops them
        both landing it, and the caller re-reads and retries on that refusal; a sequence held
        under the write lock would serialise every append behind the slowest one.
        """
        row = self._conn.execute(
            "SELECT coalesce(max(seq), 0) AS top FROM episode_event WHERE episode_id = ?",
            (episode_id,)).fetchone()
        return row["top"] + 1

    def record_orphan(self, business_session_ref: str, *, channel: str, call_date: str,
                      identity_status_final: str, candidate_count: int,
                      turn_count: int) -> None:
        """Record that a session ended without an identified caller.

        Carries no customer reference and no turn content: the only question it exists to
        answer is how often identification fails and in which way. Replacing an existing row
        for the same session rather than erroring, because a sweeper may close the same
        abandoned session twice.
        """
        with self._write_transaction():
            self._conn.execute(
                """INSERT INTO orphan_episode (
                       business_session_ref, channel, call_date, identity_status_final,
                       candidate_count, turn_count, recorded_at)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(business_session_ref) DO UPDATE SET
                       identity_status_final = excluded.identity_status_final,
                       candidate_count = excluded.candidate_count,
                       turn_count = excluded.turn_count,
                       recorded_at = excluded.recorded_at""",
                (business_session_ref, channel, call_date, identity_status_final,
                 candidate_count, turn_count,
                 datetime.now().isoformat(timespec="seconds")))

    def load_orphan(self, business_session_ref: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM orphan_episode WHERE business_session_ref = ?",
            (business_session_ref,)).fetchone()
        return dict(row) if row is not None else None

    def record_admission(self, audit_id: str, candidate_id: str, decision: str,
                         reason_code: str, *, business_session_ref: str | None = None,
                         source_turn_ref: str | None = None,
                         canonical_key: str | None = None) -> None:
        """Record a refusal without attributing it to a customer.

        A candidate rejected before identity is resolved has no subject, and one rejected for
        carrying forbidden data must not have its value stored in order to explain why.

        Idempotent on ``audit_id``, which the caller derives from the candidate and the
        reason. A replayed turn is refused again for the same reason, and one refusal is the
        honest count: a row per retry would turn a retry loop into an apparent flood of
        policy violations.
        """
        with self._write_transaction():
            self._conn.execute(
                """INSERT OR IGNORE INTO admission_audit (
                       audit_id, candidate_id, business_session_ref, source_turn_ref,
                       canonical_key, decision, reason_code, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (audit_id, candidate_id, business_session_ref, source_turn_ref,
                 canonical_key, decision, reason_code,
                 datetime.now().isoformat(timespec="seconds")))

    # ------------------------------------------------------------------ reads

    def _fact_by_write_key(self, write_key: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT fact_id, revision FROM profile_fact WHERE write_key = ?", (write_key,)
        ).fetchone()

    def load_profile(self, query: ProfileQuery) -> tuple[ProfileFact, ...]:
        """Load facts for one customer, **including stale rows**.

        Freshness is deliberately not a filter here. A WHERE clause on ``valid_until`` would
        drop exactly the rows that ``stale_warnings`` and ``must_not_ask`` are built from, so
        the caller receives them and classifies them against the business date.
        """
        statuses = sorted(status.value for status in query.include_lifecycle)
        sql = ("SELECT * FROM profile_fact WHERE customer_ref = ? "
               f"AND lifecycle_status IN ({', '.join('?' * len(statuses))})")
        params: list[Any] = [query.customer_ref, *statuses]
        if query.canonical_keys:
            keys = sorted(query.canonical_keys)
            sql += f" AND canonical_key IN ({', '.join('?' * len(keys))})"
            params.extend(keys)
        sql += " ORDER BY canonical_key, revision DESC LIMIT ?"
        params.append(query.row_cap)
        return tuple(self._fact_from_row(row)
                     for row in self._conn.execute(sql, params).fetchall())

    def load_fact_history(self, customer_ref: str,
                          canonical_key: str) -> tuple[ProfileFact, ...]:
        rows = self._conn.execute(
            "SELECT * FROM profile_fact WHERE customer_ref = ? AND canonical_key = ? "
            "ORDER BY revision", (customer_ref, canonical_key)).fetchall()
        return tuple(self._fact_from_row(row) for row in rows)

    def _fact_from_row(self, row: sqlite3.Row) -> ProfileFact:
        evidence = tuple(
            item["evidence_id"] for item in self._conn.execute(
                "SELECT evidence_id FROM fact_evidence WHERE fact_id = ? ORDER BY evidence_id",
                (row["fact_id"],)).fetchall())
        return ProfileFact(
            fact_id=row["fact_id"], customer_ref=row["customer_ref"],
            canonical_key=row["canonical_key"], btc_export_key=row["btc_export_key"],
            value=json.loads(row["value_json"]), value_type=row["value_type"],
            confirmation_status=row["confirmation_status"],
            lifecycle_status=row["lifecycle_status"],
            provenance=_provenance_from_row(row), times=_times_from_row(row),
            valid_until=row["valid_until"], resolved_at=row["resolved_at"],
            resolution_event_ref=row["resolution_event_ref"], revision=row["revision"],
            supersedes_fact_id=row["supersedes_fact_id"],
            superseded_by_fact_id=row["superseded_by_fact_id"],
            privacy_class=row["privacy_class"], retention_policy=row["retention_policy"],
            evidence_refs=evidence, write_key=row["write_key"],
            registry_version=row["registry_version"])

    def load_episodes(self, query: EpisodeQuery) -> tuple[Episode, ...]:
        sql = "SELECT * FROM episode WHERE customer_ref = ?"
        if not query.include_open:
            sql += " AND status = 'closed'"
        sql += " ORDER BY call_date DESC, opened_at DESC LIMIT ?"
        rows = self._conn.execute(sql, (query.customer_ref, query.limit)).fetchall()
        return tuple(self._episode_from_row(row) for row in rows)

    def _episode_from_row(self, row: sqlite3.Row) -> Episode:
        return Episode(
            episode_id=row["episode_id"], customer_ref=row["customer_ref"],
            business_session_ref=row["business_session_ref"],
            btc_call_ref=row["btc_call_ref"], journey_id=row["journey_id"],
            channel=row["channel"], call_date=row["call_date"], status=row["status"],
            summary_state=row["summary_state"], summary_text=row["summary_text"],
            outcome=row["outcome"],
            unresolved_items=tuple(json.loads(row["unresolved_json"])),
            opened_at=row["opened_at"], closed_at=row["closed_at"],
            close_mode=row["close_mode"], summary_model=row["summary_model"],
            prompt_version=row["prompt_version"])

    def load_episode_by_session(self, business_session_ref: str) -> Episode | None:
        """The episode for one session, open or closed.

        Returns ``None`` for a session whose caller was never identified: such a session has
        no episode by design, only an ``orphan_episode`` row.
        """
        row = self._conn.execute(
            "SELECT * FROM episode WHERE business_session_ref = ?",
            (business_session_ref,)).fetchone()
        if row is None or row["customer_ref"] is None:
            return None
        return self._episode_from_row(row)

    def load_events(self, episode_ids: tuple[str, ...]) -> tuple[EpisodeEvent, ...]:
        if not episode_ids:
            return ()
        rows = self._conn.execute(
            "SELECT * FROM episode_event WHERE episode_id IN "
            f"({', '.join('?' * len(episode_ids))}) ORDER BY episode_id, seq",
            episode_ids).fetchall()
        return tuple(
            EpisodeEvent(
                event_id=row["event_id"], episode_id=row["episode_id"],
                customer_ref=row["customer_ref"], seq=row["seq"], kind=row["kind"],
                actor_kind=row["actor_kind"], payload=json.loads(row["payload_json"]),
                provenance=_provenance_from_row(row), times=_times_from_row(row),
                btc_turn_ordinal=row["btc_turn_ordinal"],
                tool_trace_ref=json.loads(row["tool_trace_json"])
                if row["tool_trace_json"] else None,
                dedup_key=row["dedup_key"])
            for row in rows)

    def load_journeys(self, customer_ref: str,
                      open_only: bool = True) -> tuple[Journey, ...]:
        sql = "SELECT * FROM journey WHERE customer_ref = ?"
        if open_only:
            sql += " AND closed_at IS NULL"
        sql += " ORDER BY last_activity_at DESC"
        rows = self._conn.execute(sql, (customer_ref,)).fetchall()
        journeys = []
        for row in rows:
            episodes = tuple(
                item["episode_id"] for item in self._conn.execute(
                    "SELECT episode_id FROM journey_episode WHERE journey_id = ? "
                    "ORDER BY episode_id", (row["journey_id"],)).fetchall())
            journeys.append(Journey(
                journey_id=row["journey_id"], customer_ref=row["customer_ref"],
                need_scope=row["need_scope"], status=row["status"], episode_ids=episodes,
                blocker=json.loads(row["blocker_json"]) if row["blocker_json"] else None,
                pending_action=row["pending_action"], opened_at=row["opened_at"],
                last_activity_at=row["last_activity_at"], closed_at=row["closed_at"],
                transition_source=row["transition_source"]))
        return tuple(journeys)

    def load_quotes(self, customer_ref: str) -> tuple[QuoteHistory, ...]:
        rows = self._conn.execute(
            "SELECT * FROM quote_history WHERE customer_ref = ? ORDER BY quoted_on DESC",
            (customer_ref,)).fetchall()
        return tuple(
            QuoteHistory(
                quote_id=row["quote_id"], customer_ref=row["customer_ref"],
                episode_id=row["episode_id"], sku=row["sku"],
                variant_sku=row["variant_sku"], price_quoted_vnd=row["price_quoted_vnd"],
                promo_code=row["promo_code"],
                promo_conditions=json.loads(row["promo_conditions_json"]),
                quoted_on=row["quoted_on"],
                source_tool_trace=json.loads(row["source_tool_trace_json"]),
                delivery_evidence=json.loads(row["delivery_evidence_json"]))
            for row in rows)

    def load_commerce_refs(self, customer_ref: str) -> tuple[CommerceReference, ...]:
        rows = self._conn.execute(
            "SELECT * FROM commerce_reference WHERE customer_ref = ? ORDER BY observed_at DESC",
            (customer_ref,)).fetchall()
        return tuple(
            CommerceReference(
                ref_id=row["ref_id"], customer_ref=row["customer_ref"],
                ref_kind=row["ref_kind"], external_id=row["external_id"],
                result_state=row["result_state"], lifecycle_state=row["lifecycle_state"],
                variant_sku=row["variant_sku"],
                size=json.loads(row["size_json"]) if row["size_json"] else None,
                color=row["color"], source_episode_id=row["source_episode_id"],
                provenance=_provenance_from_row(row), observed_at=row["observed_at"])
            for row in rows)

    def load_write_projections(self, operation_ids: tuple[str, ...]) -> tuple[dict, ...]:
        """Everything a BTC trace entry needs, for the writes named by these operations.

        Joined here rather than assembled by the caller because the pieces live in two
        tables on purpose: the ledger holds the trace locator and the turn ordinal as
        separate columns, and the fact holds the key and value. Storing the joined
        ``"call_1#turn3"`` string would invite joining it a second time.

        Only committed writes are returned. A conflict or a refusal has no place in
        ``memory_writes``: the trace records what memory now holds, not what was attempted.
        """
        if not operation_ids:
            return ()
        placeholders = ", ".join("?" * len(operation_ids))
        rows = self._conn.execute(
            f"""SELECT l.operation_id, l.op, l.customer_ref, l.btc_call_ref,
                       l.btc_turn_ordinal, l.record_id, l.revision,
                       f.btc_export_key, f.canonical_key, f.value_json,
                       f.confirmation_status
                  FROM operation_ledger AS l
                  LEFT JOIN profile_fact AS f ON f.fact_id = l.record_id
                 WHERE l.operation_id IN ({placeholders})
                   AND l.commit_status = 'committed'
                 ORDER BY l.recorded_at, l.operation_id""",
            operation_ids).fetchall()
        return tuple(dict(row) for row in rows)

    def find_operations(self, prefix: str) -> tuple[str, ...]:
        """Committed operation ids beginning with ``prefix``, oldest first.

        For a caller that derives its own operation ids and wants to know which of them
        landed — the evaluation adapter projecting one turn's writes, where the response has
        already been returned and cannot carry them.
        """
        rows = self._conn.execute(
            "SELECT operation_id FROM operation_ledger WHERE operation_id LIKE ? "
            "AND commit_status = 'committed' ORDER BY recorded_at, operation_id",
            (prefix.replace("%", "") + "%",)).fetchall()
        return tuple(row["operation_id"] for row in rows)

    def count_prior_sessions(self, customer_ref: str) -> int:
        """Distinct sessions, not events and not BTC call locators.

        ``CallBrief.n_previous_sessions`` asks how many times this customer was in contact.
        Counting events would report a number no field asks for, and counting call locators
        would miss a session that never appeared in a graded scenario.
        """
        row = self._conn.execute(
            "SELECT count(DISTINCT business_session_ref) AS n FROM episode "
            "WHERE customer_ref = ?", (customer_ref,)).fetchone()
        return row["n"] or 0

    # ------------------------------------------------------------------ erasure

    def _delete_evidence(self, column: str, values: list[str]) -> None:
        """Delete evidence rows by one column. Named so the two passes read as two passes."""
        if not values:
            return
        placeholders = ", ".join("?" * len(values))
        self._conn.execute(
            f"DELETE FROM evidence_ref WHERE {column} IN ({placeholders})", values)

    def sessions_for(self, customer_ref: str) -> tuple[str, ...]:
        """Session references belonging to this customer.

        Read *before* an erasure, because afterwards there is nothing left to read them from,
        and the caller needs them to clear what lives outside this store: the session's PII
        vault and its graph checkpoint.
        """
        rows = self._conn.execute(
            "SELECT DISTINCT business_session_ref FROM episode WHERE customer_ref = ?",
            (customer_ref,)).fetchall()
        return tuple(row["business_session_ref"] for row in rows)

    def erasure_report(self, customer_ref: str) -> dict[str, int]:
        """What is still attributable to this customer, per table.

        The design asks for an erasure provable with a query; this is that query. It counts
        rather than returns rows, so verifying an erasure does not reproduce the data whose
        absence it is verifying.
        """
        counts: dict[str, int] = {}
        for table in ("profile_fact", "episode", "journey", "quote_history",
                      "commerce_reference", "episode_event"):
            counts[table] = self._conn.execute(
                f"SELECT count(*) AS n FROM {table} WHERE customer_ref = ?",
                (customer_ref,)).fetchone()["n"]
        counts["evidence_ref"] = self._conn.execute(
            "SELECT count(*) AS n FROM evidence_ref WHERE source_session_ref IN "
            "(SELECT business_session_ref FROM episode WHERE customer_ref = ?)",
            (customer_ref,)).fetchone()["n"]
        counts["operation_ledger"] = self._conn.execute(
            "SELECT count(*) AS n FROM operation_ledger WHERE customer_ref = ?",
            (customer_ref,)).fetchone()["n"]
        return counts

    def erase_customer(self, customer_ref: str, reason: str) -> WriteReceipt:
        """Remove the rows this store owns, and record exactly that much.

        Covers what the design names: facts, episodes, events, quotes, commerce references,
        journeys, **and the evidence excerpts**, which the first version of this method left
        behind. An evidence row holds a quote of what the customer said, so leaving one is
        leaving the conversation.

        ``operation_ledger`` is **redacted rather than deleted**, a deliberate deviation from
        the design's wording. Deleting those rows removes the only record that an operation
        already happened, so a replayed write would be re-created from scratch and resurrect
        the erased fact. Redaction keeps that protection, since a replay then finds its
        receipt and writes nothing, while removing the link to the person, which is what the
        requirement is for.

        ``verification_status`` stays ``rows_removed`` rather than anything stronger. WAL
        frames, backups, derived indexes, exported traces and the CRM seed are outside this
        store, so claiming physical erasure here would claim something this code cannot see.
        """
        # Not from the clock: a float timestamp near 1.7e9 has ~0.2us of resolution left, so
        # two erasures in one tick collided on the primary key. The time is in requested_at.
        marker_id = f"del-{uuid4().hex}"
        with self._write_transaction():
            episodes = [row["episode_id"] for row in self._conn.execute(
                "SELECT episode_id FROM episode WHERE customer_ref = ?",
                (customer_ref,)).fetchall()]
            sessions = [row["business_session_ref"] for row in self._conn.execute(
                "SELECT DISTINCT business_session_ref FROM episode "
                "WHERE customer_ref = ?", (customer_ref,)).fetchall()]
            # Collected before the facts go: fact_evidence cascades away with them, and after
            # that nothing links an evidence row to the customer any more.
            evidence_ids = [row["evidence_id"] for row in self._conn.execute(
                "SELECT DISTINCT e.evidence_id FROM evidence_ref AS e "
                "JOIN fact_evidence AS fe ON fe.evidence_id = e.evidence_id "
                "JOIN profile_fact AS f ON f.fact_id = fe.fact_id "
                "WHERE f.customer_ref = ?", (customer_ref,)).fetchall()]
            self._conn.execute(
                "UPDATE profile_fact SET supersedes_fact_id = NULL, "
                "superseded_by_fact_id = NULL WHERE customer_ref = ?", (customer_ref,))
            # Order follows the references: an episode still points at its journey, so the
            # journey cannot go first.
            if episodes:
                placeholders = ", ".join("?" * len(episodes))
                self._conn.execute(
                    f"DELETE FROM episode_event WHERE episode_id IN ({placeholders})",
                    episodes)
            for table in ("quote_history", "commerce_reference", "profile_fact",
                          "episode", "journey"):
                self._conn.execute(f"DELETE FROM {table} WHERE customer_ref = ?",
                                   (customer_ref,))
            # After the facts, so fact_evidence no longer references these rows. Both routes
            # are needed: a quote reached through a surviving fact, and one recorded against
            # a session whose fact was superseded away earlier.
            self._delete_evidence("evidence_id", evidence_ids)
            self._delete_evidence("source_session_ref", sessions)
            # ``commit_status`` becomes ``rejected`` rather than staying ``committed``, for
            # two reasons that happen to agree. A receipt may only claim a commit if it can
            # name the record and revision, and both are being removed; and for the only
            # caller that reads this row — a replay asking "did my write land?" — the honest
            # answer after an erasure is that the write will not be honoured. The operation
            # stays on record, so the replay still writes nothing.
            #
            # ``record_id`` goes too, although it is only a hash. It is derived from the
            # customer, the key and the value, so keeping it would let someone confirm that a
            # given person stated a given value by recomputing it.
            self._conn.execute(
                "UPDATE operation_ledger SET customer_ref = NULL, write_key = NULL, "
                "record_id = NULL, revision = NULL, superseded_id = NULL, "
                "btc_call_ref = NULL, btc_turn_ordinal = NULL, "
                "commit_status = 'rejected', reason_code = 'erased' "
                "WHERE customer_ref = ?", (customer_ref,))
            self._conn.execute(
                """INSERT INTO deletion_marker (
                       marker_id, customer_ref, scope, requested_at, effective_at,
                       completed_at, anonymized_order_history, verification_status, reason)
                   VALUES (?,?,'all',?,?,?,1,'rows_removed',?)""",
                (marker_id, customer_ref,
                 datetime.now().isoformat(timespec="seconds"),
                 datetime.now().isoformat(timespec="seconds"),
                 datetime.now().isoformat(timespec="seconds"), reason))
        return WriteReceipt(
            operation_id=marker_id, write_key=None, customer_ref=customer_ref,
            op=WriteOp.DELETE, commit_status=CommitStatus.COMMITTED,
            record_id=marker_id, revision=1)


def _integrity_reason(error: sqlite3.IntegrityError) -> str:
    """Turn SQLite's message into a stable reason code the caller can branch on.

    A unique-constraint message names the columns, not the index, so these match on the
    column set: ``UNIQUE constraint failed: profile_fact.customer_ref,
    profile_fact.canonical_key``. Matching on index names looks tidier and silently falls
    through to ``integrity_error``.
    """
    message = str(error).lower()
    if "profile_fact.write_key" in message:
        return "duplicate_write_key"
    if "profile_fact.canonical_key" in message:
        return "another_current_fact_exists"
    if "episode_event.dedup_key" in message:
        return "duplicate_event"
    if "episode_event.seq" in message:
        return "duplicate_event_seq"
    if "episode.business_session_ref" in message:
        return "duplicate_session"
    if "foreign key" in message:
        return "missing_reference"
    if "check constraint" in message:
        return "constraint_violation"
    return "integrity_error"
