ALTER TABLE conversations ADD COLUMN identity_status TEXT NOT NULL DEFAULT 'unresolved' CHECK(identity_status IN ('unresolved','not_found','ambiguous','resolved','error'));
ALTER TABLE conversations ADD COLUMN customer_ref TEXT;
CREATE INDEX conversations_created_cursor ON conversations(created_at DESC,id DESC);
CREATE INDEX handoffs_conversation_latest ON handoffs(conversation_id,cursor DESC);
