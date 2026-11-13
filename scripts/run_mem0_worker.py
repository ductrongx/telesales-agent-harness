"""Drain the Mem0 extraction queue.

Run it after a call, after an evaluation, or on a timer -- never inside a turn. Extraction
costs an LLM call per batch, which is exactly why the queue exists.

    python scripts/run_mem0_worker.py --db outputs/memory.sqlite3
    python scripts/run_mem0_worker.py --db outputs/memory.sqlite3 --status
    python scripts/run_mem0_worker.py --db outputs/memory.sqlite3 --dry-run

``--dry-run`` leases nothing and calls nothing. It reports what the queue holds and what
would be refused for missing evidence, which is the cheap way to find out that a run
produced no queueable observations before paying to discover it.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from ecommerce_callcenter_agent.memory.batch import (  # noqa: E402
    BATCH_SIZE, BatchExtractionWorker,
)
from ecommerce_callcenter_agent.memory.mem0_queue import Mem0Queue  # noqa: E402
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", required=True, help="path to the memory SQLite file")
    parser.add_argument("--customer", help="drain only this customer_ref")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--max-batches", type=int, default=50)
    parser.add_argument("--status", action="store_true",
                        help="print queue counts and recent failures, then exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would be extracted without calling Mem0")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    path = Path(args.db)
    if not path.exists():
        print(f"no memory database at {path}", file=sys.stderr)
        return 2

    with SqliteMemoryStore(path) as store:
        store.migrate()
        queue = Mem0Queue(store.connection)

        if args.status or args.dry_run:
            report = {"counts": queue.counts(), "failures": queue.failures()}
            if args.dry_run:
                # Lease and immediately hand back: the only way to see what the worker
                # would refuse is to apply the worker's own rules to a real lease.
                items = queue.lease(limit=args.batch_size, customer_ref=args.customer)
                report["would_extract"] = [
                    {"customer_ref": item.customer_ref, "scope": item.scope,
                     "content": item.content, "has_evidence": item.has_evidence}
                    for item in items]
                queue.fail([item.queue_id for item in items], "dry_run")
                # ``fail`` counted an attempt against each row, which a dry run must not
                # do -- it would spend part of the retry budget on looking.
                for item in items:
                    store.connection.execute(
                        "UPDATE mem0_queue SET attempts = attempts - 1, "
                        "last_error = NULL WHERE queue_id = ?", (item.queue_id,))
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        backend = _backend()
        if backend is None:
            return 3
        worker = BatchExtractionWorker(queue, backend, batch_size=args.batch_size)
        results = worker.drain(max_batches=args.max_batches)
        summary = {
            "batches": len(results),
            "written": sum(result.written for result in results),
            "duplicates": sum(result.duplicates for result in results),
            "failed": sum(result.failed for result in results),
            "skipped": _merge(result.skipped for result in results),
            "counts_after": queue.counts(),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1 if summary["failed"] else 0


def _backend():
    from ecommerce_callcenter_agent.memory.mem0_backend import (
        Mem0SemanticMemory, Mem0Unavailable,
    )
    try:
        return Mem0SemanticMemory.open()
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
