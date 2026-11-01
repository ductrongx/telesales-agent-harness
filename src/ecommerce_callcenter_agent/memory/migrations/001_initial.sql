-- Initial memory schema.
--
-- Migrations are the only definition of this schema. There is deliberately no schema.sql
-- beside them: two files describing one schema drift apart, and the one that drifts is always
-- the one nobody runs. To see the current shape, run the migrations against an empty file.
--
-- Every table is STRICT (SQLite 3.37+), so a column typed INTEGER refuses the string "22".
-- That matters here more than usual: a quoted price stored as text scores as a wrong claim,
-- and the EAV-shaped profile table is exactly where a type would otherwise slip through.
--
-- Values are stored as JSON text with their declared type beside them, rather than spread
-- across typed columns. The registry already validates the value against a JSON schema, and
-- one column keeps the round trip exact for objects and booleans alike.

CREATE TABLE schema_migrations (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT    NOT NULL
) STRICT;

-- ---------------------------------------------------------------- evidence

CREATE TABLE evidence_ref (
    evidence_id         TEXT PRIMARY KEY,
    source_system       TEXT NOT NULL,
    source_session_ref  TEXT,
    source_turn_ref     TEXT,
    tool_call_ref       TEXT,
    -- Only stored when the excerpt passed the PII filter; otherwise the refs above are the
    -- whole of the evidence.
    quote               TEXT,
    verification_status TEXT NOT NULL,
    retention_class     TEXT NOT NULL,
    recorded_at         TEXT NOT NULL,
    CHECK (verification_status IN ('verified', 'imported_historical', 'unverified')),
    CHECK (source_session_ref IS NOT NULL OR tool_call_ref IS NOT NULL)
) STRICT;

-- ---------------------------------------------------------------- profile

CREATE TABLE profile_fact (
    fact_id               TEXT PRIMARY KEY,
    customer_ref          TEXT    NOT NULL,
    canonical_key         TEXT    NOT NULL,
    btc_export_key        TEXT    NOT NULL,
    value_json            TEXT    NOT NULL,
    value_type            TEXT    NOT NULL,
    confirmation_status   TEXT    NOT NULL,
    lifecycle_status      TEXT    NOT NULL,

    -- Provenance, flattened: a fact has exactly one source.
    source_kind           TEXT    NOT NULL,
    source_session_ref    TEXT    NOT NULL,
    source_turn_ref       TEXT,
    tool_call_ref         TEXT,
    tool_outcome          TEXT,
    source_text           TEXT,
    source_system_ref     TEXT,

    -- Four separate instants. recorded_at is audit only and never answers a validity
    -- question; every such question compares against the request's call_date.
    occurred_at           TEXT    NOT NULL,
    observed_at           TEXT    NOT NULL,
    effective_at          TEXT    NOT NULL,
    recorded_at           TEXT,
    valid_until           TEXT,

    -- Group 5 of the business spec ends a blocker on resolution OR after 30 days, whichever
    -- comes first, so resolution needs somewhere to be recorded.
    resolved_at           TEXT,
    resolution_event_ref  TEXT,

    revision              INTEGER NOT NULL,
    supersedes_fact_id    TEXT REFERENCES profile_fact(fact_id),
    -- Deferred on purpose. A supersede closes the old row by pointing it at the new one and
    -- inserts the new one pointing back, and the partial unique index below forbids both
    -- being current at once. So neither statement can come first under an immediate check:
    -- the pair is only consistent at COMMIT, which is exactly what this clause says.
    superseded_by_fact_id TEXT REFERENCES profile_fact(fact_id)
                               DEFERRABLE INITIALLY DEFERRED,

    privacy_class         TEXT    NOT NULL,
    retention_policy      TEXT    NOT NULL,
    write_key             TEXT    NOT NULL,
    registry_version      INTEGER NOT NULL,

    CHECK (confirmation_status IN ('stated', 'confirmed', 'disputed')),
    CHECK (lifecycle_status IN ('active', 'stale', 'superseded', 'expired', 'deleted')),
    -- 'inferred' is a candidate state and 'forbidden' data never reaches storage, so neither
    -- is representable here rather than merely discouraged.
    CHECK (privacy_class IN ('storable', 'trusted_only')),
    CHECK (retention_policy IN ('ttl', 'keep_as_history', 'lifecycle_bound')),
    CHECK (value_type IN ('integer', 'boolean', 'string', 'object', 'date')),
    CHECK (revision >= 1),
    CHECK (resolution_event_ref IS NULL OR resolved_at IS NOT NULL)
) STRICT;

-- Content idempotency: replaying a turn produces the same write_key and cannot insert twice.
CREATE UNIQUE INDEX ux_profile_write_key ON profile_fact (write_key);

-- The central invariant: at most one row currently represents a key for a customer.
-- A disputed fact still occupies that slot (its lifecycle is active); it is simply not usable
-- as a current value, which is a read-path decision rather than a storage one.
CREATE UNIQUE INDEX ux_profile_current ON profile_fact (customer_ref, canonical_key)
    WHERE lifecycle_status IN ('active', 'stale');

-- Read path: facts for one customer, with freshness decided afterwards.
CREATE INDEX idx_profile_customer ON profile_fact (customer_ref, lifecycle_status, valid_until);

-- Audit path: every revision of one key, oldest first.
CREATE INDEX idx_profile_history ON profile_fact (customer_ref, canonical_key, revision);

CREATE TABLE fact_evidence (
    fact_id     TEXT NOT NULL REFERENCES profile_fact(fact_id) ON DELETE CASCADE,
    evidence_id TEXT NOT NULL REFERENCES evidence_ref(evidence_id),
    PRIMARY KEY (fact_id, evidence_id)
) STRICT;

-- ---------------------------------------------------------------- episodic

CREATE TABLE journey (
    journey_id        TEXT PRIMARY KEY,
    customer_ref      TEXT NOT NULL,
    need_scope        TEXT NOT NULL,
    status            TEXT NOT NULL,
    blocker_json      TEXT,
    pending_action    TEXT,
    opened_at         TEXT NOT NULL,
    last_activity_at  TEXT NOT NULL,
    closed_at         TEXT,
    transition_source TEXT,
    CHECK (status IN ('consulting', 'waiting_decision', 'callback_scheduled',
                      'ordering', 'ordered', 'declined', 'stale'))
) STRICT;

CREATE INDEX idx_journey_customer ON journey (customer_ref, status, last_activity_at);

CREATE TABLE episode (
    episode_id           TEXT PRIMARY KEY,
    -- Null while identity is unresolved: an ambiguous caller must not be attached to a
    -- guessed customer, and the session still needs somewhere to accumulate.
    customer_ref         TEXT,
    business_session_ref TEXT NOT NULL,
    -- A BTC trace locator, not the session's identity. In the public samples each call falls
    -- on its own day so the two coincide; a chat session can span days, so they stay apart.
    btc_call_ref         TEXT,
    journey_id           TEXT REFERENCES journey(journey_id),
    channel              TEXT NOT NULL,
    call_date            TEXT NOT NULL,
    status               TEXT NOT NULL,
    summary_state        TEXT NOT NULL,
    summary_text         TEXT,
    outcome              TEXT,
    unresolved_json      TEXT NOT NULL DEFAULT '[]',
    opened_at            TEXT NOT NULL,
    closed_at            TEXT,
    close_mode           TEXT,
    summary_model        TEXT,
    prompt_version       TEXT,
    CHECK (channel IN ('hotline', 'chat_fanpage', 'zalo_oa', 'web_chat', 'other')),
    CHECK (status IN ('open', 'closed')),
    CHECK (summary_state IN ('none', 'provisional', 'final')),
    CHECK (close_mode IS NULL OR close_mode IN ('explicit', 'handoff',
                                                'speaker_changed', 'timeout')),
    -- Fixed by the BTC call brief schema; an invented outcome would not project.
    CHECK (outcome IS NULL OR outcome IN ('hen_goi_lai', 'chot_don', 'tu_choi',
                                          'chuyen_may', 'khac')),
    CHECK ((status = 'open'  AND closed_at IS NULL     AND close_mode IS NULL)
        OR (status = 'closed' AND closed_at IS NOT NULL AND close_mode IS NOT NULL)),
    CHECK ((summary_state = 'none' AND summary_text IS NULL)
        OR (summary_state <> 'none' AND summary_text IS NOT NULL
            AND length(summary_text) BETWEEN 20 AND 800))
) STRICT;

-- One session is one episode, whoever it later turns out to belong to.
CREATE UNIQUE INDEX ux_episode_session ON episode (business_session_ref);
CREATE INDEX idx_episode_customer ON episode (customer_ref, call_date DESC);

CREATE TABLE episode_event (
    event_id         TEXT    PRIMARY KEY,
    episode_id       TEXT    NOT NULL REFERENCES episode(episode_id) ON DELETE CASCADE,
    customer_ref     TEXT,
    seq              INTEGER NOT NULL,
    kind             TEXT    NOT NULL,
    actor_kind       TEXT    NOT NULL,
    payload_json     TEXT    NOT NULL,
    btc_turn_ordinal INTEGER,
    tool_trace_json  TEXT,
    dedup_key        TEXT    NOT NULL,

    source_kind        TEXT NOT NULL,
    source_session_ref TEXT NOT NULL,
    source_turn_ref    TEXT,
    tool_call_ref      TEXT,
    tool_outcome       TEXT,
    source_text        TEXT,
    source_system_ref  TEXT,

    occurred_at      TEXT    NOT NULL,
    observed_at      TEXT    NOT NULL,
    effective_at     TEXT    NOT NULL,
    recorded_at      TEXT,

    CHECK (seq >= 1),
    CHECK (actor_kind IN ('customer', 'agent', 'tool', 'system')),
    -- A timeout proves nothing, so an unknown outcome cannot be filed as a confirmation.
    CHECK (kind <> 'tool_confirmed' OR tool_outcome = 'committed'),
    CHECK (kind <> 'tool_unknown'   OR tool_outcome = 'unknown')
) STRICT;

CREATE UNIQUE INDEX ux_event_dedup ON episode_event (dedup_key);
CREATE UNIQUE INDEX ux_event_seq   ON episode_event (episode_id, seq);
CREATE INDEX idx_event_episode     ON episode_event (episode_id, seq);

CREATE TABLE journey_episode (
    journey_id TEXT NOT NULL REFERENCES journey(journey_id)  ON DELETE CASCADE,
    episode_id TEXT NOT NULL REFERENCES episode(episode_id)  ON DELETE CASCADE,
    PRIMARY KEY (journey_id, episode_id)
) STRICT;

-- ---------------------------------------------------------------- commerce-adjacent

CREATE TABLE quote_history (
    quote_id             TEXT    PRIMARY KEY,
    customer_ref         TEXT    NOT NULL,
    episode_id           TEXT    NOT NULL REFERENCES episode(episode_id) ON DELETE CASCADE,
    sku                  TEXT    NOT NULL,
    variant_sku          TEXT,
    price_quoted_vnd     INTEGER NOT NULL,
    promo_code           TEXT,
    promo_conditions_json TEXT   NOT NULL DEFAULT '{}',
    quoted_on            TEXT    NOT NULL,
    source_tool_trace_json TEXT  NOT NULL,
    -- Required: calling the pricing tool is not quoting. The graded slot is the price the
    -- customer heard, so a lookup nobody voiced must not become quote history.
    delivery_evidence_json TEXT  NOT NULL,
    CHECK (price_quoted_vnd >= 0)
) STRICT;

CREATE INDEX idx_quote_customer ON quote_history (customer_ref, quoted_on DESC);

CREATE TABLE commerce_reference (
    ref_id             TEXT PRIMARY KEY,
    customer_ref       TEXT NOT NULL,
    ref_kind           TEXT NOT NULL,
    external_id        TEXT NOT NULL,
    result_state       TEXT NOT NULL,
    lifecycle_state    TEXT,
    variant_sku        TEXT,
    size_json          TEXT,
    color              TEXT,
    source_episode_id  TEXT NOT NULL REFERENCES episode(episode_id) ON DELETE CASCADE,

    source_kind        TEXT NOT NULL,
    source_session_ref TEXT NOT NULL,
    source_turn_ref    TEXT,
    tool_call_ref      TEXT,
    tool_outcome       TEXT,
    source_text        TEXT,
    source_system_ref  TEXT,

    observed_at        TEXT NOT NULL,
    CHECK (ref_kind IN ('order', 'callback', 'support_request')),
    -- 'unknown' is a first-class state: a timeout leaves the outcome genuinely undecided and
    -- must not be collapsed into success or failure.
    CHECK (result_state IN ('committed', 'unknown', 'failed'))
) STRICT;

CREATE INDEX idx_commerce_customer ON commerce_reference (customer_ref, ref_kind);
CREATE UNIQUE INDEX ux_commerce_external ON commerce_reference (ref_kind, external_id);

-- ---------------------------------------------------------------- ledgers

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
    CHECK (op IN ('create', 'promote', 'supersede', 'delete')),
    CHECK (commit_status IN ('committed', 'conflict', 'rejected', 'deferred',
                             'failed', 'unknown'))
) STRICT;

CREATE INDEX idx_ledger_write_key ON operation_ledger (write_key);
CREATE INDEX idx_ledger_customer  ON operation_ledger (customer_ref, recorded_at);

-- Rejections and deferrals happen before a subject is verified, so they cannot be filed
-- against a customer. Keyed by candidate and session instead, and carrying no value: a
-- candidate refused for containing forbidden data must not be stored in order to say so.
CREATE TABLE admission_audit (
    audit_id             TEXT PRIMARY KEY,
    candidate_id         TEXT NOT NULL,
    business_session_ref TEXT,
    source_turn_ref      TEXT,
    canonical_key        TEXT,
    decision             TEXT NOT NULL,
    reason_code          TEXT NOT NULL,
    recorded_at          TEXT NOT NULL,
    CHECK (decision IN ('reject', 'defer'))
) STRICT;

CREATE INDEX idx_admission_session ON admission_audit (business_session_ref, recorded_at);

CREATE TABLE deletion_marker (
    marker_id                 TEXT    PRIMARY KEY,
    customer_ref              TEXT    NOT NULL,
    scope                     TEXT    NOT NULL,
    requested_at              TEXT    NOT NULL,
    effective_at              TEXT,
    completed_at              TEXT,
    anonymized_order_history  INTEGER NOT NULL DEFAULT 1,
    -- Records what was proven, not what was hoped: rows removed from these tables is
    -- demonstrable here, while WAL, backups, derived indexes and the CRM seed are not.
    verification_status       TEXT    NOT NULL,
    reason                    TEXT,
    CHECK (scope IN ('profile', 'episodic', 'quote', 'evidence', 'derived', 'all')),
    CHECK (anonymized_order_history IN (0, 1)),
    CHECK (verification_status IN ('requested', 'rows_removed', 'externally_verified'))
) STRICT;

CREATE INDEX idx_deletion_customer ON deletion_marker (customer_ref, requested_at);
