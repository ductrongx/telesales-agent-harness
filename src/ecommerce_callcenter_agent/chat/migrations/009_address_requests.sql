CREATE TABLE address_requests (
 id TEXT PRIMARY KEY,
 conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 turn_id TEXT NOT NULL,
 order_id TEXT NOT NULL,
 address TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending',
 staff_id TEXT,
 note TEXT,
 created_at TEXT NOT NULL,
 decided_at TEXT,
 UNIQUE(conversation_id, turn_id, order_id)
);
CREATE INDEX address_requests_status ON address_requests(status, created_at)
