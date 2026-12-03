CREATE TABLE copilot_turns (
 conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
 source_sequence INTEGER NOT NULL,
 owner_version INTEGER NOT NULL,
 status TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0,
 payload TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX copilot_turns_latest ON copilot_turns(conversation_id, source_sequence DESC);
