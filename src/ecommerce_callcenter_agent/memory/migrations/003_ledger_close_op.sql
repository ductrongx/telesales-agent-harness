-- operation_ledger: allow 'close' as an operation.
--
-- Closing an episode was recorded as 'create'. The store upserts the row either way, so
-- nothing was stored wrongly -- but the ledger, the only record that an operation happened,
-- held two identical "created" lines for one episode and none saying the call ever ended.
--
-- 'supersede' must name the record it replaces, and that rule is about facts; 'promote'
-- means a confirmation strengthened a value. Either would be a quieter version of the same
-- mislabel. 'close' has no BTC trace op: an episode carries no export key, so the projection
-- already skipped it under any op.
--
-- SQLite cannot alter a CHECK in place, so the table is rebuilt. Nothing references it by
-- foreign key, and its two indexes go with the old table and are recreated below.

ALTER TABLE operation_ledger RENAME TO operation_ledger_old;

CREATE TABLE operation_ledger (
    operation_id     TEXT PRIMARY KEY,
    write_key        TEXT,
    customer_ref     TEXT,
    op               TEXT NOT NULL,
    commit_status    TEXT NOT NULL,
    record_id        TEXT,
    revision         INTEGER,
    superseded_id    TEXT,
    reason_code      TEXT,
    -- Two separate fields, assembled into "call_1#turn3" exactly once at projection time.
    -- Storing the joined string invites joining it a second time.
    btc_call_ref     TEXT,
    btc_turn_ordinal INTEGER,
    authorized_actor TEXT NOT NULL,
    recorded_at      TEXT NOT NULL,
    CHECK (op IN ('create', 'promote', 'supersede', 'delete', 'close')),
    CHECK (commit_status IN ('committed', 'conflict', 'rejected', 'deferred',
                             'failed', 'unknown'))
) STRICT;

-- Columns listed, not SELECT *: a column added to one table and not the other then fails
-- here instead of shifting every value one place to the left.
INSERT INTO operation_ledger (
    operation_id, write_key, customer_ref, op, commit_status, record_id, revision,
    superseded_id, reason_code, btc_call_ref, btc_turn_ordinal, authorized_actor, recorded_at)
SELECT
    operation_id, write_key, customer_ref, op, commit_status, record_id, revision,
    superseded_id, reason_code, btc_call_ref, btc_turn_ordinal, authorized_actor, recorded_at
FROM operation_ledger_old;

DROP TABLE operation_ledger_old;

CREATE INDEX idx_ledger_write_key ON operation_ledger (write_key);
CREATE INDEX idx_ledger_customer  ON operation_ledger (customer_ref, recorded_at);
