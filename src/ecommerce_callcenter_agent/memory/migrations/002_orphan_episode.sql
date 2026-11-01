-- orphan_episode: the record of a session whose caller was never identified.
--
-- Migration 001 made episode.customer_ref nullable, which the schema design permits and
-- points from. That is not enough on its own: an episode row with its events attached but no
-- verified subject is still conversation content stored about an unidentified person, which is
-- the thing the identity rules exist to prevent. So an unresolved session gets a row here
-- instead, and nothing else.
--
-- What it deliberately cannot hold: a customer reference, a guessed one, the candidate ids
-- that were considered, or any turn content. candidate_count is a number because the list of
-- candidates is a list of other customers' identities, and the only question this table is
-- here to answer is how often identification fails and in which way.
--
-- It is never read into a call brief or a prompt. Its one consumer is evaluation analysis.

CREATE TABLE orphan_episode (
    business_session_ref  TEXT    PRIMARY KEY,
    channel               TEXT    NOT NULL,
    call_date             TEXT    NOT NULL,
    identity_status_final TEXT    NOT NULL,
    candidate_count       INTEGER NOT NULL,
    turn_count            INTEGER NOT NULL,
    recorded_at           TEXT    NOT NULL,
    CHECK (channel IN ('hotline', 'chat_fanpage', 'zalo_oa', 'web_chat', 'other')),
    CHECK (identity_status_final IN ('unresolved', 'not_found', 'ambiguous', 'error')),
    CHECK (candidate_count >= 0),
    CHECK (turn_count >= 0)
) STRICT;

CREATE INDEX idx_orphan_date ON orphan_episode (call_date);
