ALTER TABLE callbacks ADD COLUMN customer_ref TEXT;

UPDATE callbacks
SET customer_ref = (
    SELECT customer_ref FROM conversations
    WHERE conversations.id = callbacks.conversation_id AND identity_status = 'resolved'
);
