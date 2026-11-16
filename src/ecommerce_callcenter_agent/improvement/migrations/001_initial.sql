CREATE TABLE IF NOT EXISTS feedback_events (
  id TEXT PRIMARY KEY, source_type TEXT NOT NULL CHECK(source_type IN ('call_outcome','auto_eval')),
  run_id TEXT NOT NULL, scenario_id TEXT NOT NULL, call TEXT NOT NULL, turn INTEGER,
  signal_name TEXT NOT NULL, signal_value TEXT NOT NULL, evidence_ref TEXT NOT NULL,
  evidence_hash TEXT, payload_json TEXT NOT NULL, dedupe_key TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS feedback_call_idx ON feedback_events(run_id, scenario_id, call);
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, mechanism TEXT NOT NULL CHECK(mechanism='exemplar_bank'),
  status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','superseded')),
  intent TEXT, situation TEXT NOT NULL, draft_json TEXT NOT NULL,
  rationale TEXT NOT NULL, content_hash TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposal_feedback (
  proposal_id TEXT NOT NULL REFERENCES proposals(id),
  feedback_id TEXT NOT NULL REFERENCES feedback_events(id),
  PRIMARY KEY(proposal_id, feedback_id)
);
CREATE TABLE IF NOT EXISTS review_decisions (
  id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL REFERENCES proposals(id),
  reviewer_id TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('approve','reject')),
  reason TEXT NOT NULL, reviewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exemplars (
  id TEXT PRIMARY KEY, proposal_id TEXT NOT NULL UNIQUE REFERENCES proposals(id),
  intent TEXT NOT NULL, tags_json TEXT NOT NULL, example_json TEXT NOT NULL,
  content_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS releases (
  id TEXT PRIMARY KEY, version TEXT NOT NULL UNIQUE, parent_release_id TEXT REFERENCES releases(id),
  manifest_json TEXT NOT NULL, manifest_hash TEXT NOT NULL UNIQUE,
  approved_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS release_exemplars (
  release_id TEXT NOT NULL REFERENCES releases(id), exemplar_id TEXT NOT NULL REFERENCES exemplars(id),
  PRIMARY KEY(release_id, exemplar_id)
);
CREATE TABLE IF NOT EXISTS activation_log (
  id TEXT PRIMARY KEY, from_release_id TEXT REFERENCES releases(id),
  to_release_id TEXT REFERENCES releases(id), actor_id TEXT NOT NULL,
  reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS active_release (
  singleton INTEGER PRIMARY KEY CHECK(singleton=1), release_id TEXT REFERENCES releases(id)
);
INSERT OR IGNORE INTO active_release(singleton, release_id) VALUES(1, NULL);
CREATE TRIGGER IF NOT EXISTS releases_no_update BEFORE UPDATE ON releases
  BEGIN SELECT RAISE(ABORT, 'release manifests are immutable'); END;
CREATE TRIGGER IF NOT EXISTS releases_no_delete BEFORE DELETE ON releases
  BEGIN SELECT RAISE(ABORT, 'release manifests are immutable'); END;
CREATE TRIGGER IF NOT EXISTS release_exemplars_no_update BEFORE UPDATE ON release_exemplars
  BEGIN SELECT RAISE(ABORT, 'release membership is immutable'); END;
CREATE TRIGGER IF NOT EXISTS release_exemplars_no_delete BEFORE DELETE ON release_exemplars
  BEGIN SELECT RAISE(ABORT, 'release membership is immutable'); END;
