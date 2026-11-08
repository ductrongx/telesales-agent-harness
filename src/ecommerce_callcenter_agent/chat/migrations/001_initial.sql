CREATE TABLE chat_schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
CREATE TABLE conversations(
 id TEXT PRIMARY KEY, channel TEXT NOT NULL, call_date TEXT NOT NULL, identifiers TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','closed')),
 owner_type TEXT NOT NULL CHECK(owner_type IN ('agent','queue','staff')),
 assigned_staff_id TEXT, version INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE messages(
 id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id), sequence INTEGER NOT NULL,
 sender_type TEXT NOT NULL, sender_id TEXT NOT NULL, content TEXT NOT NULL, client_message_id TEXT,
 in_reply_to TEXT, created_at TEXT NOT NULL, receipt TEXT, processing_status TEXT NOT NULL,
 owner_version INTEGER, UNIQUE(conversation_id,sequence), UNIQUE(conversation_id,client_message_id));
CREATE UNIQUE INDEX one_agent_reply ON messages(in_reply_to) WHERE sender_type='agent' AND in_reply_to IS NOT NULL;
CREATE TABLE handoffs(
 id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id), turn_id TEXT NOT NULL,
 call_id TEXT NOT NULL, provider TEXT NOT NULL, external_ticket_id TEXT, provider_status TEXT NOT NULL,
 status TEXT NOT NULL, brief_snapshot TEXT NOT NULL, assigned_staff_id TEXT, error_code TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, cursor INTEGER NOT NULL);
CREATE UNIQUE INDEX handoff_turn ON handoffs(conversation_id,turn_id,call_id);
CREATE UNIQUE INDEX one_active_handoff ON handoffs(conversation_id) WHERE status IN ('submitting','queued','unknown','accepted');
CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL REFERENCES conversations(id), type TEXT NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX events_conversation_cursor ON events(conversation_id,id);
CREATE TABLE handoff_cursors(id INTEGER PRIMARY KEY AUTOINCREMENT);
