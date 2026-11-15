"""The Mem0 sync outbox: durable jobs keyed by subject, and the current-memory map.

Two tables, two jobs, and one rule that explains both key designs.

``semantic_key`` identifies *what a memory is about* -- which customer, which scope, which
subject, which field -- and deliberately never the value. That is what makes a change of
mind work: when the customer moves from black to white, the new job carries the same
semantic key as the old memory, so the worker knows it is replacing something rather than
adding beside it. Keying by value, which the first version of this did, produced two Mem0
memories that both read as current.

``job_id`` adds ``source_event_id`` and ``source_version`` to that key. A replayed turn
produces an identical job and collides on the unique constraint; a genuinely newer value
produces a different one and supersedes.

Nothing here calls Mem0, and nothing here decides what is worth remembering. It is the
durable boundary between a turn that has committed and a worker that has not run yet.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Literal

Kind = Literal["profile", "episodic"]

#: Spec default. A worker that dies frees its work after this, without a supervisor.
LEASE_SECONDS = 60

#: Bounded retries. Beyond this a job is kept as evidence of a systematic failure rather
#: than retried forever or dropped.
MAX_ATTEMPTS = 5

#: ``2 ** attempt`` seconds, capped. Jitter is applied by the worker, not stored here.
BACKOFF_CAP_SECONDS = 300

PENDING, LEASED, EXTRACTING, VALIDATED, SYNCING = (
    "pending", "leased", "extracting", "validated", "syncing")
DONE, RETRY, DEAD_LETTER, CANCELLED, NEEDS_RECONCILE = (
    "done", "retry", "dead_letter", "cancelled", "needs_reconcile")

#: Statuses a worker may claim. ``retry`` re-enters only once its backoff has elapsed;
#: the four in-flight ones re-enter only once their lease has expired.
_CLAIMABLE = (PENDING, RETRY, LEASED, EXTRACTING, VALIDATED, SYNCING)

#: Terminal. A job in one of these is never claimed again.
_TERMINAL = (DONE, DEAD_LETTER, CANCELLED)


def _digest(*parts: Any) -> str:
    return hashlib.sha256(
        "\u001f".join("" if part is None else str(part) for part in parts)
        .encode("utf-8")).hexdigest()


def semantic_key(*, customer_ref: str, kind: Kind, scope: str | None,
                 subject_ref: str | None, canonical_key: str | None) -> str:
    """Identity of the subject a memory is about. Never includes the value."""
    return _digest(customer_ref, kind, scope or "", subject_ref or "", canonical_key or "")


def external_key(*, customer_ref: str, kind: Kind, scope: str | None,
                 subject_ref: str | None, canonical_key: str | None) -> str:
    """The same subject in a readable form, carried to Mem0 as metadata.

    Readable on purpose: it is what a reconcile searches on after a lost acknowledgement,
    and an opaque hash would make that lookup unverifiable by a human reading the store.
    It carries no value and no identifier beyond the customer reference the store already
    uses everywhere.
    """
    parts = [kind, customer_ref]
    if scope:
        parts.append(scope)
    if subject_ref and subject_ref != scope:
        parts.append(subject_ref)
    parts.append(canonical_key or "summary")
    return ":".join(str(part) for part in parts)


def job_id(*, customer_ref: str, kind: Kind, source_event_id: str,
           source_version: int, key: str) -> str:
    return _digest(customer_ref, kind, source_event_id, source_version, key)


@dataclass(frozen=True, slots=True)
class SyncJob:
    """One outbox row as the worker sees it."""

    job_id: str
    customer_ref: str
    session_ref: str | None
    source_event_id: str
    memory_kind: Kind
    semantic_key: str
    external_key: str
    source_version: int
    payload: dict[str, Any]
    status: str
    attempts: int

    @property
    def op(self) -> str:
        """``set``, ``supersede`` or ``delete``, as the committed SQL write reported it."""
        return str(self.payload.get("op") or "set")

    @property
    def text(self) -> str:
        return str(self.payload.get("text") or "")

    @property
    def source_refs(self) -> list[str]:
        refs = self.payload.get("source_refs")
        return [str(ref) for ref in refs] if isinstance(refs, list) else []


@dataclass(frozen=True, slots=True)
class CurrentRef:
    """The one memory Mem0 currently holds for a subject."""

    customer_ref: str
    semantic_key: str
    memory_kind: Kind
    external_key: str
    mem0_id: str | None
    source_version: int
    sync_status: str


class SyncOutbox:
    """Reads and writes ``mem0_sync_outbox`` and ``mem0_sync_ref``.

    Every method takes the connection it is given. When that connection is already inside
    a transaction the store opened, these writes join it -- which is the whole point of
    :meth:`enqueue` being callable from inside ``WriteEngine``.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._conn.row_factory = sqlite3.Row

    def require_connection(self, connection: sqlite3.Connection) -> None:
        """Refuse to enqueue onto a connection other than the one in the turn's transaction.

        The outbox is durable only because its INSERT joins the same transaction as the
        domain write. A second connection would commit separately, which is exactly the
        lost-job window the design exists to close -- and it would do so silently.
        """
        if connection is not self._conn:
            raise ValueError(
                "the sync outbox must share the connection that owns the transaction")

    # -- write side ------------------------------------------------------------------

    def enqueue(self, *, customer_ref: str, kind: Kind, source_event_id: str,
                source_version: int, payload: dict[str, Any],
                scope: str | None = None, subject_ref: str | None = None,
                canonical_key: str | None = None, session_ref: str | None = None,
                tx: sqlite3.Connection | None = None,
                now: datetime | None = None) -> str | None:
        """Queue one subject for sync. ``None`` when this exact job is already queued.

        Called from inside the turn's transaction. It must therefore do no I/O beyond
        this connection and must never raise on a duplicate -- a replayed turn offering
        the same job again is the normal case, not an error.
        """
        if tx is not None:
            # An explicit transaction handle is a claim that this INSERT joins a durable
            # boundary someone else owns. Both halves are checked: the same connection,
            # and actually inside a transaction. A handle that is neither would commit on
            # its own and reopen the lost-job window this design exists to close.
            self.require_connection(tx)
            if not tx.in_transaction:
                raise ValueError("enqueue(tx=...) requires an open transaction")
        if not customer_ref or not source_event_id:
            return None
        key = semantic_key(customer_ref=customer_ref, kind=kind, scope=scope,
                           subject_ref=subject_ref, canonical_key=canonical_key)
        readable = external_key(customer_ref=customer_ref, kind=kind, scope=scope,
                                subject_ref=subject_ref, canonical_key=canonical_key)
        identifier = job_id(customer_ref=customer_ref, kind=kind,
                            source_event_id=source_event_id,
                            source_version=source_version, key=key)
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        # ``ON CONFLICT DO NOTHING``, never ``INSERT OR IGNORE``: the latter swallows
        # every constraint, so an invalid row -- a bad kind, a negative version -- would
        # be reported as "already queued" and silently dropped. Only a uniqueness
        # conflict means already queued; everything else is a bug that must surface.
        cursor = self._conn.execute(
            """INSERT INTO mem0_sync_outbox
               (job_id, customer_ref, session_ref, source_event_id, memory_kind,
                semantic_key, external_key, source_version, safe_payload_json,
                status, attempts, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
               ON CONFLICT DO NOTHING""",
            (identifier, customer_ref, session_ref, source_event_id, kind, key,
             readable, int(source_version),
             json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
             PENDING, stamp, stamp))
        if not cursor.rowcount:
            return None
        # A newer version of the same subject makes any older unstarted job pointless.
        # Cancelled rather than deleted: the journal of what was superseded is the thing
        # that makes a surprising Mem0 state explainable later.
        self._conn.execute(
            f"""UPDATE mem0_sync_outbox
                SET status = '{CANCELLED}', last_error_code = 'superseded_by_newer',
                    updated_at = ?, leased_until = NULL
                WHERE customer_ref = ? AND semantic_key = ? AND source_version < ?
                  AND status NOT IN {_TERMINAL}""",
            (stamp, customer_ref, key, int(source_version)))
        return identifier

    # -- claim side ------------------------------------------------------------------

    def claim(self, *, limit: int = 25, customer_ref: str | None = None,
              now: datetime | None = None) -> list[SyncJob]:
        """Lease up to ``limit`` jobs for one customer.

        One customer per claim, always: a Mem0 batch reconciles its inputs against each
        other, so two customers in one batch could let one person's statement rewrite the
        other's memory. The first eligible row decides whose turn it is.
        """
        if self._conn.in_transaction:
            # A worker claiming inside the writer's open transaction would lease jobs that
            # are not durable yet, and would hold the write lock for the length of a remote
            # call. Neither is recoverable, so this is refused rather than serialised.
            raise RuntimeError("claim() must not run inside an open write transaction")
        moment = now or datetime.now()
        stamp = moment.isoformat(timespec="seconds")
        rows = self._conn.execute(
            f"""SELECT * FROM mem0_sync_outbox
                WHERE status IN {_CLAIMABLE}
                  AND attempts < ?
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                  AND (status = '{PENDING}' OR status = '{RETRY}'
                       OR leased_until IS NULL OR leased_until < ?)
                  AND (? IS NULL OR customer_ref = ?)
                ORDER BY created_at, job_id""",
            (MAX_ATTEMPTS, stamp, stamp, customer_ref, customer_ref)).fetchall()
        if not rows:
            return []
        owner = rows[0]["customer_ref"]
        batch = [row for row in rows if row["customer_ref"] == owner][:limit]
        until = (moment + timedelta(seconds=LEASE_SECONDS)).isoformat(timespec="seconds")
        self._conn.executemany(
            f"UPDATE mem0_sync_outbox SET status = '{LEASED}', leased_until = ?, "
            "updated_at = ? WHERE job_id = ?",
            [(until, stamp, row["job_id"]) for row in batch])
        return [_as_job(row) for row in batch]

    def advance(self, job_ids: Iterable[str], status: str, *,
                now: datetime | None = None, error_code: str | None = None) -> None:
        """Move jobs to the next lifecycle state, extending their lease.

        The intermediate states exist so a crashed worker can tell whether it died before
        or after touching Mem0. ``syncing`` is the one that matters: a job found in it
        after a crash may already have a remote memory and must be reconciled, not retried.
        """
        moment = now or datetime.now()
        stamp = moment.isoformat(timespec="seconds")
        until = (moment + timedelta(seconds=LEASE_SECONDS)).isoformat(timespec="seconds")
        self._conn.executemany(
            "UPDATE mem0_sync_outbox SET status = ?, updated_at = ?, leased_until = ?, "
            "last_error_code = ? WHERE job_id = ?",
            [(status, stamp, None if status in _TERMINAL else until, error_code, job)
             for job in job_ids])

    def finish(self, job_ids: Iterable[str], *, now: datetime | None = None) -> None:
        self.advance(job_ids, DONE, now=now)

    def cancel(self, job_ids: Iterable[str], reason: str, *,
               now: datetime | None = None) -> None:
        """Retire jobs that must never run: tombstoned customer, superseded subject."""
        self.advance(job_ids, CANCELLED, now=now, error_code=reason)

    def fail(self, job_ids: Iterable[str], error_code: str, *,
             now: datetime | None = None) -> None:
        """Count an attempt and schedule a backoff, or give up after ``MAX_ATTEMPTS``."""
        moment = now or datetime.now()
        stamp = moment.isoformat(timespec="seconds")
        for job in job_ids:
            row = self._conn.execute(
                "SELECT attempts FROM mem0_sync_outbox WHERE job_id = ?", (job,)).fetchone()
            if row is None:
                continue
            attempts = int(row["attempts"]) + 1
            delay = min(BACKOFF_CAP_SECONDS, 2 ** attempts)
            retry_at = (moment + timedelta(seconds=delay)).isoformat(timespec="seconds")
            terminal = attempts >= MAX_ATTEMPTS
            self._conn.execute(
                "UPDATE mem0_sync_outbox SET attempts = ?, status = ?, "
                "next_retry_at = ?, leased_until = NULL, last_error_code = ?, "
                "updated_at = ? WHERE job_id = ?",
                (attempts, DEAD_LETTER if terminal else RETRY,
                 None if terminal else retry_at, error_code[:120], stamp, job))

    def needs_reconcile(self, job_ids: Iterable[str], error_code: str, *,
                        now: datetime | None = None) -> None:
        """A remote call whose outcome is unknown. Never retried blindly.

        This is the honest state for "we sent an add and did not hear back": the memory
        may exist. Retrying would risk a duplicate, and failing would risk an orphan, so
        the job waits for a reconcile against the subject's external key.
        """
        self.advance(job_ids, NEEDS_RECONCILE, now=now, error_code=error_code)

    # -- current refs ----------------------------------------------------------------

    def current_ref(self, customer_ref: str, key: str) -> CurrentRef | None:
        row = self._conn.execute(
            "SELECT * FROM mem0_sync_ref WHERE customer_ref = ? AND semantic_key = ?",
            (customer_ref, key)).fetchone()
        return _as_ref(row) if row else None

    def record_ref(self, *, job: SyncJob, mem0_id: str | None, sync_status: str,
                   source_turn_ref: str | None = None,
                   now: datetime | None = None) -> None:
        """Point a subject at the memory that now represents it.

        An upsert on ``(customer_ref, semantic_key)``: one current memory per subject, by
        primary key rather than by convention. A supersede lands here as an update, which
        is why two versions cannot both be current.
        """
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        self._conn.execute(
            """INSERT INTO mem0_sync_ref
               (customer_ref, semantic_key, memory_kind, external_key, mem0_id,
                source_version, sync_status, source_turn_ref, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (customer_ref, semantic_key) DO UPDATE SET
                 mem0_id = excluded.mem0_id,
                 source_version = excluded.source_version,
                 sync_status = excluded.sync_status,
                 source_turn_ref = excluded.source_turn_ref,
                 external_key = excluded.external_key,
                 updated_at = excluded.updated_at""",
            (job.customer_ref, job.semantic_key, job.memory_kind, job.external_key,
             mem0_id, job.source_version, sync_status, source_turn_ref, stamp))

    def refs_for(self, customer_ref: str) -> list[CurrentRef]:
        rows = self._conn.execute(
            "SELECT * FROM mem0_sync_ref WHERE customer_ref = ? ORDER BY semantic_key",
            (customer_ref,)).fetchall()
        return [_as_ref(row) for row in rows]

    # -- erasure ---------------------------------------------------------------------

    def tombstoned(self, customer_ref: str) -> bool:
        """Whether an erasure request blocks every write for this customer.

        Read from ``deletion_marker``, the table the rest of the system already uses, so
        a tombstone written by the capture path stops a worker that is already running.
        """
        row = self._conn.execute(
            "SELECT 1 FROM deletion_marker WHERE customer_ref = ? LIMIT 1",
            (customer_ref,)).fetchone()
        return row is not None

    def forget_customer(self, customer_ref: str, *,
                        now: datetime | None = None) -> list[str]:
        """Scrub queued content, cancel unfinished work, and retain remote delete locators.

        Refs are marked ``deleted`` rather than removed: the remote delete may still fail,
        and a row saying "this should be gone" is what makes that detectable. Rows are
        dropped only once the caller confirms Mem0 no longer holds them.
        """
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        self._conn.execute(
            f"""UPDATE mem0_sync_outbox SET
                status = CASE WHEN status IN {_TERMINAL} THEN status ELSE '{CANCELLED}' END,
                safe_payload_json = '{{}}', last_error_code = 'right_to_delete',
                leased_until = NULL, updated_at = ? WHERE customer_ref = ?""",
            (stamp, customer_ref))
        rows = self._conn.execute(
            "SELECT mem0_id FROM mem0_sync_ref WHERE customer_ref = ? "
            "AND mem0_id IS NOT NULL", (customer_ref,)).fetchall()
        self._conn.execute(
            "UPDATE mem0_sync_ref SET sync_status = 'deleted', updated_at = ? "
            "WHERE customer_ref = ?", (stamp, customer_ref))
        return [row["mem0_id"] for row in rows]

    def drop_refs(self, customer_ref: str) -> None:
        """Remove refs once the remote memories are confirmed gone."""
        self._conn.execute(
            "DELETE FROM mem0_sync_ref WHERE customer_ref = ? AND sync_status = 'deleted'",
            (customer_ref,))

    # -- observation -----------------------------------------------------------------

    def counts(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, count(*) AS n FROM mem0_sync_outbox GROUP BY status").fetchall()
        return {row["status"]: row["n"] for row in rows}

    def lag_seconds(self, now: datetime | None = None) -> float:
        """Age of the oldest unfinished job: the queue-lag signal the spec asks for."""
        row = self._conn.execute(
            f"SELECT min(created_at) AS oldest FROM mem0_sync_outbox "
            f"WHERE status NOT IN {_TERMINAL}").fetchone()
        if row is None or not row["oldest"]:
            return 0.0
        try:
            oldest = datetime.fromisoformat(row["oldest"])
        except ValueError:
            return 0.0
        return max(0.0, ((now or datetime.now()) - oldest).total_seconds())

    def stuck(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            f"""SELECT job_id, customer_ref, status, attempts, last_error_code
                FROM mem0_sync_outbox
                WHERE status IN ('{DEAD_LETTER}', '{NEEDS_RECONCILE}')
                ORDER BY updated_at DESC LIMIT ?""", (limit,)).fetchall()
        return [dict(row) for row in rows]


def _as_job(row: sqlite3.Row) -> SyncJob:
    try:
        payload = json.loads(row["safe_payload_json"])
    except (TypeError, ValueError):
        payload = {}
    return SyncJob(
        job_id=row["job_id"], customer_ref=row["customer_ref"],
        session_ref=row["session_ref"], source_event_id=row["source_event_id"],
        memory_kind=row["memory_kind"], semantic_key=row["semantic_key"],
        external_key=row["external_key"], source_version=row["source_version"],
        payload=payload if isinstance(payload, dict) else {},
        status=row["status"], attempts=row["attempts"])


def _as_ref(row: sqlite3.Row) -> CurrentRef:
    return CurrentRef(
        customer_ref=row["customer_ref"], semantic_key=row["semantic_key"],
        memory_kind=row["memory_kind"], external_key=row["external_key"],
        mem0_id=row["mem0_id"], source_version=row["source_version"],
        sync_status=row["sync_status"])
