"""Batch Mem0 extraction: the background half of the memory write path.

This is the box the architecture draws as ``Event Capture -> Batch Mem0 Extraction ->
Profile/Episodic``. It runs after the turn, never inside it, and nothing in the LangGraph
loop calls it.

The order of the checks is the design. Each one exists because of a specific way the
previous version could be wrong:

1. **Tombstone first.** An erasure request must beat work already queued, including work
   a worker is holding. Checked at claim, and again immediately before the remote call.
2. **Evidence.** A memory nothing can be traced to is a claim about a customer we cannot
   show the origin of.
3. **Compare-and-set on the source version.** Between queueing and syncing, the customer
   may have changed their mind. Writing the older text would make Mem0 disagree with SQL,
   and nothing downstream would notice. A job whose version is no longer current is
   cancelled, not written.
4. **Confirmed write.** An ``add`` that timed out may have landed. That is reported as
   needing reconcile, never as a failure to retry, because a blind retry is exactly how
   one subject ends up with two memories.

A ``supersede`` updates the memory the subject already points at, so two versions are
never both current. The ref table's primary key is what enforces that; this module just
has to use it.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from ecommerce_callcenter_agent.memory.mem0_gateway import (
    Mem0Gateway, WriteUnconfirmed,
)
from ecommerce_callcenter_agent.memory.outbox import (
    EXTRACTING, SYNCING, SyncJob, SyncOutbox, VALIDATED,
)

_log = logging.getLogger(__name__)

#: Jobs per claim. Large enough that one call's facts reconcile together, small enough to
#: stay inside one model context if extraction is ever needed.
BATCH_SIZE = 25

_NO_EVIDENCE = "no_evidence"
_STALE_VERSION = "stale_source_version"
_TOMBSTONED = "customer_tombstoned"
_NO_TEXT = "empty_memory_text"


@dataclass(slots=True)
class BatchResult:
    """What one drain did. Every number is counted from an outcome, never intended."""

    claimed: int = 0
    added: int = 0
    updated: int = 0
    deleted: int = 0
    cancelled: dict[str, int] = field(default_factory=dict)
    failed: int = 0
    unconfirmed: int = 0
    llm_calls: int = 0
    error: str | None = None

    @property
    def did_work(self) -> bool:
        return bool(self.claimed)

    def as_dict(self) -> dict[str, Any]:
        return {"claimed": self.claimed, "added": self.added, "updated": self.updated,
                "deleted": self.deleted, "cancelled": dict(self.cancelled),
                "failed": self.failed, "unconfirmed": self.unconfirmed,
                "llm_calls": self.llm_calls, "error": self.error}


class BatchWorker:
    """Drains the sync outbox. Safe to run repeatedly, and safe to interrupt."""

    def __init__(self, outbox: SyncOutbox, gateway: Mem0Gateway, *,
                 batch_size: int = BATCH_SIZE,
                 current_version: Callable[[SyncJob], int | None] | None = None) -> None:
        self._outbox = outbox
        self._gateway = gateway
        self._batch_size = batch_size
        # How to ask SQL what version a subject is on now. Injected so the check can be
        # exercised without a full store, and so a deployment can widen it later.
        self._current_version = current_version or self._version_from_ref

    def drain_once(self, *, customer_ref: str | None = None,
                   now: datetime | None = None) -> BatchResult:
        moment = now or datetime.now()
        jobs = self._outbox.claim(limit=self._batch_size, customer_ref=customer_ref,
                                  now=moment)
        result = BatchResult(claimed=len(jobs))
        if not jobs:
            return result

        # Tombstone beats everything, including work already claimed.
        if self._outbox.tombstoned(jobs[0].customer_ref):
            self._outbox.cancel([job.job_id for job in jobs], _TOMBSTONED, now=moment)
            result.cancelled[_TOMBSTONED] = len(jobs)
            return result

        admitted = []
        for job in jobs:
            reason = self._refusal(job)
            if reason is None:
                admitted.append(job)
            else:
                self._outbox.cancel([job.job_id], reason, now=moment)
                result.cancelled[reason] = result.cancelled.get(reason, 0) + 1
        if not admitted:
            return result

        # Text is already built from the committed row, so nothing here needs an LLM.
        # ``llm_calls`` stays at zero for structured work, which is the spec's target and
        # is reported rather than assumed.
        self._outbox.advance([job.job_id for job in admitted], EXTRACTING, now=moment)
        self._outbox.advance([job.job_id for job in admitted], VALIDATED, now=moment)

        for job in admitted:
            self._sync_one(job, result, moment)
        return result

    def drain(self, *, max_batches: int = 50,
              now: datetime | None = None, customer_ref: str | None = None) -> list[BatchResult]:
        """Drain until empty or the batch ceiling. Bounded, so a filling queue cannot hang."""
        results = []
        for _ in range(max_batches):
            result = self.drain_once(now=now, customer_ref=customer_ref)
            if not result.did_work:
                break
            results.append(result)
            if result.failed or result.unconfirmed:
                break
        return results

    # -- internals -------------------------------------------------------------------

    @staticmethod
    def _refusal(job: SyncJob) -> str | None:
        if not job.source_refs:
            return _NO_EVIDENCE
        if job.op != "delete" and not job.text.strip():
            return _NO_TEXT
        return None

    def _version_from_ref(self, job: SyncJob) -> int | None:
        """Default compare-and-set: the newest version queued for this subject.

        A job is stale when a later version of the same subject exists in the outbox. A
        deployment with a richer notion of "current" injects its own callable.
        """
        rows = self._outbox._conn.execute(  # noqa: SLF001 - same module's own table
            "SELECT max(source_version) AS newest FROM mem0_sync_outbox "
            "WHERE customer_ref = ? AND semantic_key = ?",
            (job.customer_ref, job.semantic_key)).fetchone()
        return None if rows is None else rows["newest"]

    def _sync_one(self, job: SyncJob, result: BatchResult, moment: datetime) -> None:
        # Compare-and-set, immediately before the remote call and after the tombstone
        # re-check. Anything earlier would leave a window in which the customer changes
        # their mind and we write the old text anyway.
        newest = self._current_version(job)
        if newest is not None and newest > job.source_version:
            self._outbox.cancel([job.job_id], _STALE_VERSION, now=moment)
            result.cancelled[_STALE_VERSION] = result.cancelled.get(_STALE_VERSION, 0) + 1
            return
        if self._outbox.tombstoned(job.customer_ref):
            self._outbox.cancel([job.job_id], _TOMBSTONED, now=moment)
            result.cancelled[_TOMBSTONED] = result.cancelled.get(_TOMBSTONED, 0) + 1
            return

        ref = self._outbox.current_ref(job.customer_ref, job.semantic_key)
        self._outbox.advance([job.job_id], SYNCING, now=moment)
        try:
            self._apply(job, ref, result)
        except WriteUnconfirmed as error:
            # The memory may exist. Resolve by looking the subject up, not by retrying.
            self._recover(job, result, str(error), moment)
        except Exception as error:  # noqa: BLE001 - a remote call; any failure retries
            _log.warning("mem0 sync failed for %s: %s", job.external_key, error)
            self._outbox.fail([job.job_id], f"{type(error).__name__}", now=moment)
            result.failed += 1
            result.error = str(error)
        else:
            self._outbox.finish([job.job_id], now=moment)

    def _apply(self, job: SyncJob, ref: Any, result: BatchResult) -> None:
        if job.op == "delete":
            if ref is not None and ref.mem0_id:
                self._gateway.delete_one(mem0_id=ref.mem0_id)
            self._outbox.record_ref(job=job, mem0_id=None, sync_status="deleted")
            result.deleted += 1
            return
        if ref is not None and ref.mem0_id and ref.sync_status == "current":
            # The subject already has a memory. Updating it in place is what keeps a
            # supersede from leaving two memories that both read as current.
            #
            # ``current`` is required, not just an id: a ref left at ``deleted`` points
            # at a memory an erasure removed, and a ref at ``unknown`` points at one
            # whose existence was never confirmed. Updating either would resurrect
            # something, so both fall through to a fresh, confirmed write.
            remote = self._gateway.update_current(
                mem0_id=ref.mem0_id, text=job.text, source_version=job.source_version)
            result.updated += 1
        else:
            remote = self._gateway.add_prevalidated(
                customer_ref=job.customer_ref, kind=job.memory_kind, text=job.text,
                external_key=job.external_key, source_refs=job.source_refs,
                source_version=job.source_version, session_ref=job.session_ref)
            result.added += 1
        self._outbox.record_ref(job=job, mem0_id=remote.mem0_id, sync_status="current")

    def _recover(self, job: SyncJob, result: BatchResult, error: str,
                 moment: datetime) -> None:
        """Resolve an unknown remote outcome by looking the subject up.

        Adoption is permanent, so every condition is checked before it. Matching the
        external key alone would be enough to attach another customer's memory on a
        filter bug, or to bring back one an erasure had just removed.
        """
        # An erasure that arrived during the remote call wins. Adopting here would
        # resurrect exactly what the tombstone was written to remove.
        if self._outbox.tombstoned(job.customer_ref):
            self._outbox.cancel([job.job_id], _TOMBSTONED, now=moment)
            result.cancelled[_TOMBSTONED] = result.cancelled.get(_TOMBSTONED, 0) + 1
            return
        found = None
        try:
            found = self._gateway.reconcile(customer_ref=job.customer_ref,
                                            external_key=job.external_key,
                                            kind=job.memory_kind)
        except Exception:  # noqa: BLE001 - reconcile failing leaves the job unresolved
            _log.warning("reconcile unavailable for %s", job.external_key, exc_info=True)
        if found and self._adoptable(job, found):
            self._outbox.record_ref(job=job, mem0_id=found, sync_status="current")
            self._outbox.finish([job.job_id], now=moment)
            result.added += 1
            return
        self._outbox.record_ref(job=job, mem0_id=None, sync_status="unknown")
        self._outbox.needs_reconcile([job.job_id], error[:120], now=moment)
        result.unconfirmed += 1

    def _adoptable(self, job: SyncJob, mem0_id: str) -> bool:
        """Whether this orphan may be claimed as the subject's current memory.

        Two refusals, both about a memory that already belongs to something else. A
        remote id already linked to a *different* subject would otherwise be pointed at
        two subjects at once -- the partial unique index would reject the write, but
        reaching it means the lookup matched something it should not have. A ref already
        at a newer version means the subject moved on while this job was in flight.
        """
        row = self._outbox._conn.execute(  # noqa: SLF001 - same package's own table
            "SELECT semantic_key, source_version, sync_status FROM mem0_sync_ref "
            "WHERE customer_ref = ? AND mem0_id = ?",
            (job.customer_ref, mem0_id)).fetchone()
        if row is None:
            return True
        if row["semantic_key"] != job.semantic_key:
            _log.warning("refusing to adopt %s: already linked to another subject",
                         mem0_id)
            return False
        if row["sync_status"] == "deleted":
            _log.warning("refusing to adopt %s: the subject was erased", mem0_id)
            return False
        return int(row["source_version"]) <= int(job.source_version)

    # -- erasure ---------------------------------------------------------------------

    def erase_customer(self, customer_ref: str) -> dict[str, Any]:
        """Right-to-delete, reported only on what was confirmed.

        Jobs are cancelled first so nothing re-creates a memory mid-erasure. Refs are
        kept, marked ``deleted``, until each remote delete is acknowledged -- a row that
        says "this should be gone" is how a failed delete stays visible.
        """
        refs = self._outbox.refs_for(customer_ref)
        memory_ids = set(self._outbox.forget_customer(customer_ref))
        removed, failed = 0, []
        for ref in refs:
            if ref.mem0_id is not None:
                continue
            try:
                found = self._gateway.reconcile(customer_ref=customer_ref,
                                                external_key=ref.external_key,
                                                kind=ref.memory_kind)
                if found:
                    memory_ids.add(found)
            except Exception as error:  # noqa: BLE001 - unknown copies stay visible
                failed.append({"external_key": ref.external_key,
                               "error": type(error).__name__})
        for memory_id in memory_ids:
            try:
                self._gateway.delete_one(mem0_id=memory_id)
                removed += 1
            except Exception as error:  # noqa: BLE001 - reported, never swallowed
                failed.append({"mem0_id": memory_id, "error": type(error).__name__})
        if not failed:
            self._outbox.drop_refs(customer_ref)
        return {"cancelled_jobs": True, "memories_removed": removed,
                "failed": failed, "complete": not failed}


def backoff_seconds(attempt: int, *, cap: int = 300) -> float:
    """``2 ** attempt`` with jitter, capped. Jitter is what stops a retry storm."""
    return min(cap, 2 ** max(0, attempt)) * (0.5 + random.random() / 2)


# -- command line --------------------------------------------------------------------
#
# ``python -m ecommerce_callcenter_agent.memory.batch_worker --db <path> --once``
#
# Run it after a call, after an evaluation, or on a timer. Never inside a turn: a batch
# costs an LLM call only when extraction is needed, but it always costs a network round
# trip, and the customer must not wait for either.


def _parser():
    import argparse

    parser = argparse.ArgumentParser(prog="batch_worker", description=__doc__)
    parser.add_argument("--db", required=True, help="path to the memory SQLite file")
    parser.add_argument("--once", action="store_true", help="one batch, then exit")
    parser.add_argument("--limit", type=int, default=BATCH_SIZE)
    parser.add_argument("--customer", help="drain only this customer_ref")
    parser.add_argument("--collection", help="semantic collection; match the writer's namespace")
    parser.add_argument("--status", action="store_true",
                        help="print queue counts, lag and stuck jobs, then exit")
    parser.add_argument("--erase", metavar="CUSTOMER_REF",
                        help="right-to-delete: cancel jobs and remove that customer's memories")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    import json
    import sys
    from pathlib import Path

    from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    path = Path(args.db)
    if not path.exists():
        print(f"no memory database at {path}", file=sys.stderr)
        return 2

    with SqliteMemoryStore(path) as store:
        store.migrate()
        outbox = SyncOutbox(store.connection)
        if args.status:
            print(json.dumps({"counts": outbox.counts(),
                              "lag_seconds": round(outbox.lag_seconds(), 1),
                              "stuck": outbox.stuck()}, ensure_ascii=False, indent=2))
            return 0

        if args.erase:
            store.erase_customer(args.erase, "trusted worker erasure request")
        gateway = _open_gateway(args.collection)
        if gateway is None:
            return 3
        worker = BatchWorker(outbox, gateway, batch_size=args.limit)
        if args.erase:
            report = worker.erase_customer(args.erase)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["complete"] else 1
        results = ([worker.drain_once(customer_ref=args.customer)] if args.once
                   else worker.drain(customer_ref=args.customer))
        summary = {
            "batches": len(results),
            "added": sum(r.added for r in results),
            "updated": sum(r.updated for r in results),
            "deleted": sum(r.deleted for r in results),
            "failed": sum(r.failed for r in results),
            "unconfirmed": sum(r.unconfirmed for r in results),
            "llm_calls": sum(r.llm_calls for r in results),
            "cancelled": _merge(r.cancelled for r in results),
            "counts_after": outbox.counts(),
            "lag_seconds": round(outbox.lag_seconds(), 1),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1 if summary["failed"] or summary["unconfirmed"] else 0


def _open_gateway(collection: str | None = None):
    import sys
    from ecommerce_callcenter_agent.memory.mem0_gateway import (
        Mem0Unavailable, configured_gateway,
    )
    try:
        return configured_gateway(collection)
    except Mem0Unavailable as error:
        print(f"semantic backend unavailable: {error}", file=sys.stderr)
        return None


def _merge(dicts) -> dict[str, int]:
    merged: dict[str, int] = {}
    for item in dicts:
        for key, count in item.items():
            merged[key] = merged.get(key, 0) + count
    return merged


if __name__ == "__main__":
    raise SystemExit(main())
