"""Batch Mem0 extraction: the worker between the event journal and semantic memory.

This is the box the architecture diagram draws as ``Event Capture -> Batch Mem0
Extraction -> Profile/Episodic``. It exists for one reason: Mem0 extraction runs an LLM,
and an LLM must never sit between a customer's sentence and the agent's reply. Nothing
here is called from a graph node.

The worker's contract, in order:

1. take a lease on queued observations for **one** customer and scope,
2. refuse any whose evidence or customer scope does not hold,
3. hand the rest to Mem0 as one batch, so it can reconcile them against each other,
4. record each resulting memory id against the observation that produced it,
5. report a duplicate rather than storing it twice,
6. return failures to the queue for a bounded number of retries.

Step 2 is the one that matters most. Mem0 will happily remember whatever it is told, so
the guarantee that semantic memory contains nothing we cannot trace is enforced *before*
the call, by this module, and audited *after* it, by ``mem0_memory_link``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from ecommerce_callcenter_agent.memory.mem0_queue import Mem0Queue, QueuedItem
from ecommerce_callcenter_agent.memory.semantic import (
    SemanticMemory, SemanticWrite,
)

_log = logging.getLogger(__name__)

#: Observations per Mem0 call. Large enough that a whole call's worth of detail is
#: reconciled together -- which is what lets Mem0 notice that turn 9 contradicts turn 3 --
#: and small enough to stay inside one model context.
BATCH_SIZE = 20

_NO_EVIDENCE = "no_evidence"
_NO_CUSTOMER = "no_customer_scope"


@dataclass(slots=True)
class BatchResult:
    """What one drain did. Every number here is counted from an outcome, not intended."""

    leased: int = 0
    written: int = 0
    duplicates: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    failed: int = 0
    error: str | None = None

    @property
    def did_work(self) -> bool:
        return bool(self.leased)

    def as_dict(self) -> dict[str, object]:
        return {"leased": self.leased, "written": self.written,
                "duplicates": self.duplicates, "skipped": dict(self.skipped),
                "failed": self.failed, "error": self.error}


class BatchExtractionWorker:
    """Drains the Mem0 queue. Safe to run repeatedly, and safe to interrupt."""

    def __init__(self, queue: Mem0Queue, backend: SemanticMemory, *,
                 batch_size: int = BATCH_SIZE) -> None:
        self._queue = queue
        self._backend = backend
        self._batch_size = batch_size

    def drain_once(self, *, customer_ref: str | None = None,
                   now: datetime | None = None) -> BatchResult:
        """Process at most one batch. Returns an empty result when there is nothing."""
        moment = now or datetime.now()
        items = self._queue.lease(
            limit=self._batch_size, customer_ref=customer_ref, now=moment)
        result = BatchResult(leased=len(items))
        if not items:
            return result

        admitted, refused = self._partition(items)
        for reason, rejected in refused.items():
            self._queue.skip([item.queue_id for item in rejected], reason, now=moment)
            result.skipped[reason] = len(rejected)
        if not admitted:
            return result

        try:
            writes = self._backend.add([item.as_record() for item in admitted])
        except Exception as error:  # the backend is a network call; any failure retries
            _log.warning("mem0 batch failed for %s: %s", admitted[0].customer_ref, error)
            self._queue.fail([item.queue_id for item in admitted], str(error))
            result.failed = len(admitted)
            result.error = str(error)
            return result

        self._record(writes, admitted, result, moment)
        self._queue.complete([item.queue_id for item in admitted], now=moment)
        return result

    def drain(self, *, max_batches: int = 50,
              now: datetime | None = None) -> list[BatchResult]:
        """Keep draining until the queue is empty or the batch ceiling is reached.

        Bounded on purpose: an unbounded drain inside a request handler or a test would
        turn a queue that is filling faster than it empties into a hang.
        """
        results = []
        for _ in range(max_batches):
            result = self.drain_once(now=now)
            if not result.did_work:
                break
            results.append(result)
            if result.failed:
                break
        return results

    # -- internals -------------------------------------------------------------------

    def _partition(self, items: list[QueuedItem]
                   ) -> tuple[list[QueuedItem], dict[str, list[QueuedItem]]]:
        """Split the lease into what may be extracted and what may not, with reasons."""
        admitted: list[QueuedItem] = []
        refused: dict[str, list[QueuedItem]] = {}
        for item in items:
            reason = self._refusal(item)
            if reason is None:
                admitted.append(item)
            else:
                refused.setdefault(reason, []).append(item)
        return admitted, refused

    @staticmethod
    def _refusal(item: QueuedItem) -> str | None:
        if not item.customer_ref:
            return _NO_CUSTOMER
        if not item.has_evidence:
            return _NO_EVIDENCE
        return None

    def _record(self, writes: list[SemanticWrite], items: list[QueuedItem],
                result: BatchResult, moment: datetime) -> None:
        """Link each memory Mem0 returned to the observation batch that produced it.

        Mem0 extracts across the whole batch, so a memory need not correspond to one
        input. The link is attributed to the item whose text the memory came from when
        that is unambiguous, and to the first item of the batch otherwise -- the batch is
        single-customer and single-scope, so the attribution is never wrong about *whose*
        memory it is, only about which of their sentences.
        """
        for write in writes:
            owner = self._owner(write, items)
            if self._queue.link(write=write, item=owner, now=moment):
                result.written += 1
            else:
                result.duplicates += 1
                _log.debug("mem0 returned a memory already held for %s: %s",
                           owner.customer_ref, write.memory_id)

    @staticmethod
    def _owner(write: SemanticWrite, items: list[QueuedItem]) -> QueuedItem:
        exact = [item for item in items
                 if item.content.casefold() == write.content.casefold()]
        if len(exact) == 1:
            return exact[0]
        contained = [item for item in items
                     if write.content.casefold() in item.content.casefold()]
        return contained[0] if len(contained) == 1 else items[0]
