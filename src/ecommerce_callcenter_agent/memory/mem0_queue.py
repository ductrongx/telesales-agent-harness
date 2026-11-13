"""The queue between a finished turn and Mem0, and the link table that audits the result.

Two tables, two jobs. ``mem0_queue`` decouples an LLM-backed extraction from the
customer's reply: the write path enqueues and returns, the worker drains later.
``mem0_memory_link`` is how a memory in Mem0 can be traced back to the sentence that
produced it -- without it, Mem0 would hold claims about a customer that nothing in our own
records could justify, which is exactly the property the admission guard exists to prevent
on the SQL side.

Idempotency lives here rather than in the worker. ``queue_id`` is derived from content and
provenance, so re-running a scenario, retrying a turn or replaying a transcript enqueues
the same row and the ``INSERT OR IGNORE`` makes the second attempt a no-op. The unique
index on ``(customer_ref, scope, content_hash)`` does the same job one layer further on,
for the case where two different sentences extract to the same memory.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable

from ecommerce_callcenter_agent.memory.semantic import (
    Scope, SemanticRecord, SemanticWrite, as_json,
)

#: How long a worker may hold a row before another worker may take it. Long enough for an
#: LLM extraction plus embedding, short enough that a crashed worker frees its work in one
#: polling interval rather than wedging the queue.
LEASE_SECONDS = 300

#: After this many failures a row stops being retried and is kept as evidence. Dropping it
#: would make a systematic extraction failure invisible; retrying forever would spend the
#: LLM budget on a row that will never succeed.
MAX_ATTEMPTS = 3

_PENDING, _IN_FLIGHT, _DONE, _FAILED, _SKIPPED = (
    "pending", "in_flight", "done", "failed", "skipped")


def queue_id_for(*, customer_ref: str, scope: str, content: str,
                 source_turn_ref: str | None) -> str:
    """Content identity for one queued observation.

    Deliberately the same shape as ``profile.make_write_key``: the same sentence, from the
    same turn, about the same customer is the same observation however many times the turn
    is replayed.
    """
    material = "\u001f".join([customer_ref, scope, content, source_turn_ref or ""])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class QueuedItem:
    """One row of the queue, as the worker sees it."""

    queue_id: str
    customer_ref: str
    scope: Scope
    content: str
    metadata: dict[str, Any]
    source_kind: str
    source_session_ref: str | None
    source_turn_ref: str | None
    source_text: str | None
    episode_id: str | None
    attempts: int

    def as_record(self) -> SemanticRecord:
        return SemanticRecord(
            customer_ref=self.customer_ref, scope=self.scope, content=self.content,
            metadata=self.metadata, source_turn_ref=self.source_turn_ref,
            episode_id=self.episode_id)

    @property
    def has_evidence(self) -> bool:
        """Can this memory be attributed to something that was actually observed?

        A memory with no evidence is a claim about a customer that we cannot show the
        origin of. CRM history is the one source with no turn, by design, so it is
        attributed by its system ref instead.
        """
        if self.source_kind == "crm_historical":
            return bool(self.source_session_ref)
        return bool(self.source_turn_ref)


class Mem0Queue:
    """Reads and writes the two Mem0 tables. Knows nothing about Mem0 itself."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection
        self._conn.row_factory = sqlite3.Row

    # -- enqueue ---------------------------------------------------------------------

    def enqueue(self, *, customer_ref: str, scope: Scope, content: str,
                metadata: dict[str, Any], source_kind: str,
                source_session_ref: str | None = None,
                source_turn_ref: str | None = None, source_text: str | None = None,
                episode_id: str | None = None, now: datetime | None = None) -> str | None:
        """Queue one observation. Returns its id, or ``None`` if already queued.

        ``None`` is the common case on a retried turn and is not a failure; callers that
        count enqueues for a trace must not treat it as one.
        """
        content = (content or "").strip()
        if not content or not customer_ref:
            return None
        queue_id = queue_id_for(customer_ref=customer_ref, scope=scope, content=content,
                                source_turn_ref=source_turn_ref)
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        cursor = self._conn.execute(
            """INSERT OR IGNORE INTO mem0_queue
               (queue_id, customer_ref, scope, episode_id, content, metadata,
                source_kind, source_session_ref, source_turn_ref, source_text,
                status, attempts, enqueued_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (queue_id, customer_ref, scope, episode_id, content, as_json(metadata),
             source_kind, source_session_ref, source_turn_ref, source_text,
             _PENDING, stamp))
        return queue_id if cursor.rowcount else None

    # -- drain -----------------------------------------------------------------------

    def lease(self, *, limit: int = 20, customer_ref: str | None = None,
              now: datetime | None = None) -> list[QueuedItem]:
        """Claim up to ``limit`` rows for one customer and scope.

        One customer per lease, always: a Mem0 batch reconciles its messages against each
        other, so two customers in one batch would let one person's statement rewrite the
        other's memory. The first eligible row decides whose turn it is.
        """
        moment = now or datetime.now()
        stamp = moment.isoformat(timespec="seconds")
        rows = self._conn.execute(
            f"""SELECT * FROM mem0_queue
                WHERE (status = '{_PENDING}'
                       OR (status = '{_IN_FLIGHT}' AND (leased_until IS NULL
                                                        OR leased_until < ?)))
                  AND attempts < ?
                  AND (? IS NULL OR customer_ref = ?)
                ORDER BY enqueued_at, queue_id""",
            (stamp, MAX_ATTEMPTS, customer_ref, customer_ref)).fetchall()
        if not rows:
            return []
        head = rows[0]
        batch = [row for row in rows
                 if row["customer_ref"] == head["customer_ref"]
                 and row["scope"] == head["scope"]][:limit]
        until = (moment + timedelta(seconds=LEASE_SECONDS)).isoformat(timespec="seconds")
        self._conn.executemany(
            f"UPDATE mem0_queue SET status = '{_IN_FLIGHT}', leased_until = ? "
            "WHERE queue_id = ?",
            [(until, row["queue_id"]) for row in batch])
        return [_as_item(row) for row in batch]

    def complete(self, queue_ids: Iterable[str], *, now: datetime | None = None) -> None:
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        self._conn.executemany(
            f"UPDATE mem0_queue SET status = '{_DONE}', completed_at = ?, "
            "leased_until = NULL, last_error = NULL WHERE queue_id = ?",
            [(stamp, queue_id) for queue_id in queue_ids])

    def skip(self, queue_ids: Iterable[str], reason: str, *,
             now: datetime | None = None) -> None:
        """Retire rows that must never be extracted -- missing evidence, no customer.

        Separate from ``fail``: a skip is a decision, not an outage, and must not be
        retried or counted against the error budget.
        """
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        self._conn.executemany(
            f"UPDATE mem0_queue SET status = '{_SKIPPED}', completed_at = ?, "
            "leased_until = NULL, last_error = ? WHERE queue_id = ?",
            [(stamp, reason, queue_id) for queue_id in queue_ids])

    def fail(self, queue_ids: Iterable[str], error: str) -> None:
        """Record an attempt that did not finish, and hand the rows back.

        Rows return to ``pending`` so the next drain retries them, until ``MAX_ATTEMPTS``
        -- at which point ``lease`` stops selecting them and they stay as a record of a
        failure rather than disappearing.
        """
        message = str(error)[:500]
        self._conn.executemany(
            f"""UPDATE mem0_queue
                SET attempts = attempts + 1, last_error = ?, leased_until = NULL,
                    status = CASE WHEN attempts + 1 >= {MAX_ATTEMPTS:d}
                                  THEN '{_FAILED}' ELSE '{_PENDING}' END
                WHERE queue_id = ?""",
            [(message, queue_id) for queue_id in queue_ids])

    # -- links -----------------------------------------------------------------------

    def link(self, *, write: SemanticWrite, item: QueuedItem,
             now: datetime | None = None) -> bool:
        """Record that Mem0 holds this memory because of this observation.

        Returns whether the link is new. A collision on the dedupe index means Mem0
        produced a memory we already hold for this customer and scope -- the duplicate the
        batch is required not to create. The write is left in place and the caller is told,
        so the duplicate is visible rather than silently absorbed.
        """
        stamp = (now or datetime.now()).isoformat(timespec="seconds")
        try:
            cursor = self._conn.execute(
                """INSERT OR IGNORE INTO mem0_memory_link
                   (memory_id, queue_id, customer_ref, scope, op, content_hash,
                    source_turn_ref, linked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (write.memory_id, item.queue_id, item.customer_ref, item.scope,
                 write.op, write.hash, item.source_turn_ref, stamp))
        except sqlite3.IntegrityError:
            return False
        return bool(cursor.rowcount)

    def links_for(self, customer_ref: str,
                  scope: Scope | None = None) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """SELECT * FROM mem0_memory_link
               WHERE customer_ref = ? AND (? IS NULL OR scope = ?)
               ORDER BY linked_at, memory_id""",
            (customer_ref, scope, scope)).fetchall()
        return [dict(row) for row in rows]

    def forget_customer(self, customer_ref: str) -> list[str]:
        """Drop every link for one customer, returning the memory ids to delete in Mem0.

        Links go first and deliberately: if the Mem0 delete then fails, the system has
        forgotten where the memory came from and the orphan is detectable, which is the
        safer of the two inconsistent states for a right-to-delete request.
        """
        rows = self._conn.execute(
            "SELECT DISTINCT memory_id FROM mem0_memory_link WHERE customer_ref = ?",
            (customer_ref,)).fetchall()
        self._conn.execute(
            "DELETE FROM mem0_memory_link WHERE customer_ref = ?", (customer_ref,))
        self._conn.execute(
            f"UPDATE mem0_queue SET status = '{_SKIPPED}', last_error = 'right_to_delete' "
            f"WHERE customer_ref = ? AND status IN ('{_PENDING}', '{_IN_FLIGHT}')",
            (customer_ref,))
        return [row["memory_id"] for row in rows]

    # -- observation -----------------------------------------------------------------

    def counts(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, count(*) AS n FROM mem0_queue GROUP BY status").fetchall()
        return {row["status"]: row["n"] for row in rows}

    def failures(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            f"""SELECT queue_id, customer_ref, attempts, last_error FROM mem0_queue
                WHERE status = '{_FAILED}' ORDER BY enqueued_at DESC LIMIT ?""",
            (limit,)).fetchall()
        return [dict(row) for row in rows]


def _as_item(row: sqlite3.Row) -> QueuedItem:
    try:
        metadata = json.loads(row["metadata"])
    except (TypeError, ValueError):
        metadata = {}
    return QueuedItem(
        queue_id=row["queue_id"], customer_ref=row["customer_ref"], scope=row["scope"],
        content=row["content"], metadata=metadata if isinstance(metadata, dict) else {},
        source_kind=row["source_kind"], source_session_ref=row["source_session_ref"],
        source_turn_ref=row["source_turn_ref"], source_text=row["source_text"],
        episode_id=row["episode_id"], attempts=row["attempts"])
