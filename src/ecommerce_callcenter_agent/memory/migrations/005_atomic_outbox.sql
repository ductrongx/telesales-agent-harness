-- Legacy receipts remain NULL and require explicit reconciliation on replay.
ALTER TABLE operation_ledger ADD COLUMN payload_fingerprint TEXT;
