-- Mem0 semantic memory: the queue that feeds it, and the link back to our own evidence.
--
-- Mem0 holds free-text memories keyed by its own ids. Nothing in it is a business record:
-- the authoritative rows stay in profile_fact, episode, episode_event and journey, and a
-- Mem0 memory is a *recall aid* derived from them. These two tables are what keeps that
-- claim checkable -- every memory Mem0 holds must trace back through mem0_memory_link to a
-- queue row, and through that row to the turn that said it.
--
-- The queue exists because Mem0 extraction calls an LLM. That cannot sit on the customer's
-- reply path, so the write side only enqueues; a worker drains it afterwards. The lease
-- columns make a crashed worker recoverable without a second process watching the first.

CREATE TABLE mem0_queue (
    -- Derived from the candidate's content and provenance, so enqueueing the same
    -- observation twice (a retried turn, a replayed scenario) collides instead of queueing
    -- a second extraction of the same sentence.
    queue_id          TEXT PRIMARY KEY,
    customer_ref      TEXT NOT NULL,
    -- 'profile' outlives the call, 'episodic' belongs to one. Mem0 is partitioned on this
    -- so a profile search can never surface a single call's working detail.
    scope             TEXT NOT NULL,
    -- Which episode this came from. Null for profile-scoped observations.
    episode_id        TEXT,
    -- The text handed to Mem0. PII must already be masked by the writer: once Mem0 has it,
    -- it is in a vector store we do not control the retention of.
    content           TEXT NOT NULL,
    -- JSON. Carried into Mem0 as metadata and back out on recall, so a retrieved memory
    -- can be attributed without a second lookup.
    metadata          TEXT NOT NULL,
    -- Evidence, mirrored from Provenance. Duplicated here rather than joined because the
    -- worker must be able to refuse a candidate whose evidence has gone missing.
    source_kind       TEXT NOT NULL,
    source_session_ref TEXT,
    source_turn_ref   TEXT,
    source_text       TEXT,
    status            TEXT NOT NULL DEFAULT 'pending',
    attempts          INTEGER NOT NULL DEFAULT 0,
    last_error        TEXT,
    enqueued_at       TEXT NOT NULL,
    -- Held by the worker currently extracting this row. A lease in the past is free again.
    leased_until      TEXT,
    completed_at      TEXT,
    CHECK (scope IN ('profile', 'episodic')),
    CHECK (status IN ('pending', 'in_flight', 'done', 'failed', 'skipped')),
    CHECK (attempts >= 0)
) STRICT;

CREATE INDEX idx_mem0_queue_drain    ON mem0_queue (status, enqueued_at);
CREATE INDEX idx_mem0_queue_customer ON mem0_queue (customer_ref, scope);

CREATE TABLE mem0_memory_link (
    -- Mem0's own id. Not a foreign key: it lives in another store, and this table is how
    -- we find out that it has drifted (a link whose memory_id Mem0 no longer knows).
    memory_id       TEXT NOT NULL,
    queue_id        TEXT NOT NULL REFERENCES mem0_queue (queue_id),
    customer_ref    TEXT NOT NULL,
    scope           TEXT NOT NULL,
    -- What the batch did. 'NONE' records that Mem0 decided the memory was already there,
    -- which is the normal outcome for a restated preference and must not read as a failure.
    op              TEXT NOT NULL,
    -- Hash of the normalised memory text. The unique index below is the actual guarantee
    -- behind "batch does not create duplicate memories" -- Mem0's own dedupe is advisory,
    -- this one is enforced by the database.
    content_hash    TEXT NOT NULL,
    source_turn_ref TEXT,
    linked_at       TEXT NOT NULL,
    PRIMARY KEY (memory_id, queue_id),
    CHECK (scope IN ('profile', 'episodic')),
    CHECK (op IN ('ADD', 'UPDATE', 'DELETE', 'NONE'))
) STRICT;

CREATE UNIQUE INDEX idx_mem0_link_dedupe
    ON mem0_memory_link (customer_ref, scope, content_hash);
CREATE INDEX idx_mem0_link_customer ON mem0_memory_link (customer_ref, scope);
