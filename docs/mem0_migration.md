# Mem0 semantic memory — what moved, what did not, and why

This answers section E of the change request: which tables remain the system of record,
which become projections, and which a later migration may replace.

The short version: **nothing moved.** Mem0 was added beside SQLite, not over it. Every
business guarantee the system already made is still made by the same table that made it
before. What Mem0 adds is recall over paraphrased observations — useful for continuity,
useless as evidence, and deliberately unable to become either.

## Why not move the data

Three properties of Mem0 decide this, and all three are properties of the tool rather
than of our integration:

1. **Extraction is an LLM call.** The same input can produce different memories on
   different runs. A BTC `memory_writes` entry built from one would not be reproducible,
   and `evaluation/validation.py` checks reproducibility.
2. **Memories are paraphrases.** `"Khách cần máy cho phòng 25m2"` is not a typed value
   with a TTL, a confirmation status and an evidence row. Grading, right-to-delete and
   the staleness warnings all need those.
3. **Retention is not ours.** The vector store is local today, but the contract does not
   promise that. Nothing that must be deletable on request can live only there.

So the rule the code enforces is: *Mem0 may hold a paraphrase of a committed business
record, and nothing else.* It is enforced twice — before the call, in
`semantic_capture.py`, and after it, by `mem0_memory_link`.

## Table classification

### System of record — unchanged, authoritative

| Table | Holds | Why it cannot move |
|---|---|---|
| `profile_fact` | typed customer facts, revisions, TTL, lifecycle | BTC `facts_used` and `must_not_ask` are projected from it; supersede chains must be exact |
| `episode`, `episode_event` | the call and its ordered events | append-only audit; CR section B requires old events survive profile changes |
| `journey` , `journey_episode` | multi-call intent and blockers | spans calls; no LLM involved in deciding status |
| `quote_history` | prices the customer was actually told | the hallucination metric is graded against it |
| `commerce_reference` | orders and their lifecycle | business state, reconciled against the commerce MCP |
| `operation_ledger` | every write that was attempted | idempotency and replay depend on it |
| `admission_audit` | every candidate refused, with its reason | the record that the guard ran |
| `deletion_marker`, `evidence_ref`, `fact_evidence` | erasure and provenance | right-to-delete and attribution |

### New — infrastructure for the semantic layer

| Table | Holds | Note |
|---|---|---|
| `mem0_queue` | observations awaiting extraction | not business data; safe to truncate once `status = 'done'` |
| `mem0_memory_link` | `memory_id` ↔ customer ↔ evidence ↔ content hash | **the audit trail for Mem0.** Deleting it orphans every memory |

### Projection / cache — may be rebuilt

Nothing in SQLite is a cache of Mem0. The reverse holds: **Mem0 is a cache of SQLite.**
Dropping the vector store and re-running the queue from `mem0_memory_link`'s source
turns reconstructs it. That direction is deliberate and is what makes the backend
swappable.

### Replaced after migration

**None.** No table is scheduled for removal. If a future change does retire one, the
ordering constraint is that `mem0_memory_link.source_turn_ref` must still resolve to an
evidence row, or semantic memory loses its attribution.

## Dependency boundary

```
agent nodes ─→ memory.semantic (Protocol)
                     ├─ NullSemanticMemory      default; holds nothing
                     ├─ InMemorySemanticMemory  tests; deterministic
                     └─ Mem0SemanticMemory      mem0_backend.py — the only Mem0 importer
```

`mem0_backend.py` is the whole vendor surface. Removing Mem0 means deleting that file and
leaving the default backend in place; nothing else references the package.

## Operational notes

**Telemetry is off.** `mem0ai` ships PostHog analytics enabled by default. `MEM0_TELEMETRY`
is set to `False` in `mem0_backend.py` *above* the import, because mem0 reads it at import
time. Do not move that assignment.

**The worker is not on the reply path.** `scripts/run_mem0_worker.py` drains the queue
after a call. Nothing in the graph calls `Mem0SemanticMemory` directly.

```bash
python scripts/run_mem0_worker.py --db outputs/memory.sqlite3 --dry-run   # look first
python scripts/run_mem0_worker.py --db outputs/memory.sqlite3             # extract
python scripts/run_mem0_worker.py --db outputs/memory.sqlite3 --status    # counts
```

**Install:** `pip install -e ".[mem0]"`. Without the extra the system runs on
`NullSemanticMemory` and behaves exactly as it did before. `OPENAI_API_KEY` is required
for extraction and embedding; `MEM0_LLM_MODEL` and `MEM0_EMBED_MODEL` override the
defaults, which otherwise follow `SALES_LLM_MODEL`.

**Evaluation:** `baseline_no_memory` must keep the default backend. An LLM-backed
extractor in either arm makes the comparison non-reproducible.

## What is not done

- **No migration of existing data.** `profile_fact` and `episode_event` rows written
  before this change were never queued. A backfill script would enqueue them from their
  evidence rows; it does not exist yet, and until it runs, Mem0 only knows about calls
  taken after the change.
- **No latency or token measurement against the real backend.** Everything measured so
  far used the deterministic in-memory backend. The CR asks for these numbers and they
  are still owed.
- **`memory_writes` does not report semantic writes**, by design — a queued observation
  is not a write. Whether a completed Mem0 write should appear there is an open question
  for the BTC contract, not a bug.
