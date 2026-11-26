CREATE TABLE pii_subjects (
  subject_id TEXT PRIMARY KEY,
  customer_ref TEXT,
  wrapped_dek BLOB NOT NULL,
  key_version TEXT NOT NULL,
  next_id INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE INDEX pii_subjects_customer ON pii_subjects(customer_ref);
CREATE TABLE pii_tokens (
  subject_id TEXT NOT NULL REFERENCES pii_subjects(subject_id) ON DELETE CASCADE,
  token TEXT NOT NULL,
  kind TEXT NOT NULL,
  lookup TEXT NOT NULL,
  ciphertext BLOB NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (subject_id, token)
);
CREATE UNIQUE INDEX pii_tokens_lookup ON pii_tokens(subject_id, lookup);
CREATE TABLE pii_erasures (
  customer_ref TEXT PRIMARY KEY,
  reason TEXT NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('blocked', 'verified_complete')),
  detail TEXT NOT NULL,
  started_at TEXT NOT NULL,
  completed_at TEXT
);
