-- Reshape the Mem0 sync tables to the build spec: a keyed outbox and a current-ref map.
--
-- Migration 004 keyed a queue row by its *content*. That was wrong, and wrong in a way
-- that only shows up on the case this system exists for: when a customer changes their
-- mind, the new value hashes differently, so it queued a second job and Mem0 ended up
-- holding two memories that both read as current. A key must identify the *subject* --
-- which customer, which scope, which field -- and never the value, so a change finds the
-- memory it has to replace.
--
--   semantic_key = sha256(customer | kind | scope | subject_ref | canonical_key)
--   job_id       = sha256(customer | kind | source_event_id | source_version | semantic_key)
--
-- ``source_version`` is the revision of the SQL row the job was built from. It is what
-- lets a worker refuse to write a result computed from a value that has since been
-- superseded -- the compare-and-set immediately before the remote call.
--
-- The status set is the spec's lifecycle. ``leased``/``extracting``/``validated``/
-- ``syncing`` are not ceremony: a worker that dies has to know whether it died before or
-- after touching Mem0, and one status for "in flight" cannot answer that.
--
-- mem0_sync_ref holds exactly one current memory per (customer, semantic_key). The
-- primary key is the guarantee behind "never two versions current" -- a supersede updates
-- this row rather than inserting beside it.
--
-- 004's tables are rebuilt rather than altered: SQLite cannot add a CHECK or change a
-- unique index in place, and the old content-keyed rows cannot be re-keyed because the
-- subject they belong to was never recorded.

DROP INDEX IF EXISTS idx_mem0_queue_drain;
DROP INDEX IF EXISTS idx_mem0_queue_customer;
DROP INDEX IF EXISTS idx_mem0_link_dedupe;
DROP INDEX IF EXISTS idx_mem0_link_customer;
DROP TABLE IF EXISTS mem0_memory_link;
DROP TABLE IF EXISTS mem0_queue;

CREATE TABLE mem0_sync_outbox (
    job_id            TEXT PRIMARY KEY,
    customer_ref      TEXT NOT NULL,
    session_ref       TEXT,
    -- The SQL write this job was derived from: an operation_id from operation_ledger, or
    -- an episode_id for a summary. The journal keeps the evidence; this keeps the pointer.
    source_event_id   TEXT NOT NULL,
    memory_kind       TEXT NOT NULL,
    -- Subject identity. No value: see the header.
    semantic_key      TEXT NOT NULL,
    -- Human-readable form of the same subject, carried to Mem0 as external_key so a lost
    -- acknowledgement can be reconciled by looking the subject up rather than by guessing.
    external_key      TEXT NOT NULL,
    source_version    INTEGER NOT NULL,
    -- Already masked and already admitted when it is written here. Nothing downstream
    -- re-checks PII on the way out, so nothing unsafe may be written in.
    safe_payload_json TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending',
    attempts          INTEGER NOT NULL DEFAULT 0,
    next_retry_at     TEXT,
    leased_until      TEXT,
    last_error_code   TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    CHECK (memory_kind IN ('profile', 'episodic')),
    CHECK (status IN ('pending', 'leased', 'extracting', 'validated', 'syncing',
                      'done', 'retry', 'dead_letter', 'cancelled', 'needs_reconcile')),
    CHECK (attempts >= 0),
    CHECK (source_version >= 0),
    -- One job per subject per source version. A replayed turn collides here; a genuine
    -- new version does not.
    UNIQUE (customer_ref, semantic_key, source_version)
) STRICT;

CREATE INDEX idx_mem0_outbox_poll
    ON mem0_sync_outbox (status, next_retry_at, leased_until);
CREATE INDEX idx_mem0_outbox_customer
    ON mem0_sync_outbox (customer_ref, memory_kind);
CREATE INDEX idx_mem0_outbox_subject
    ON mem0_sync_outbox (customer_ref, semantic_key, source_version);

CREATE TABLE mem0_sync_ref (
    customer_ref   TEXT NOT NULL,
    semantic_key   TEXT NOT NULL,
    memory_kind    TEXT NOT NULL,
    external_key   TEXT NOT NULL,
    -- Mem0's own id. Null while a job is mid-flight and the remote id is not yet known,
    -- which is also the state a reconcile has to resolve.
    mem0_id        TEXT,
    source_version INTEGER NOT NULL,
    sync_status    TEXT NOT NULL,
    source_turn_ref TEXT,
    updated_at     TEXT NOT NULL,
    -- One current memory per subject. This is the constraint behind "never two versions
    -- current"; a supersede is an UPDATE of this row.
    PRIMARY KEY (customer_ref, semantic_key),
    CHECK (memory_kind IN ('profile', 'episodic')),
    CHECK (sync_status IN ('current', 'retiring', 'deleted', 'unknown'))
) STRICT;

CREATE INDEX idx_mem0_ref_customer ON mem0_sync_ref (customer_ref, memory_kind);
CREATE UNIQUE INDEX idx_mem0_ref_memory
    ON mem0_sync_ref (mem0_id) WHERE mem0_id IS NOT NULL;
