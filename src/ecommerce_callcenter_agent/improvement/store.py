"""SQLite persistence for isolated C.5 feedback, proposals, and immutable releases."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ecommerce_callcenter_agent.improvement.models import Exemplar, FeedbackEvent, ReleaseManifest


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ImprovementStore:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            path = os.environ.get("C5_DB_PATH", "data/improvement.sqlite3")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA busy_timeout=30000")
        self.migrate()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def migrate(self):
        self.db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        if self.db.execute("SELECT 1 FROM schema_migrations WHERE version=1").fetchone():
            return
        migration = Path(__file__).with_name("migrations") / "001_initial.sql"
        self.db.executescript(migration.read_text(encoding="utf-8"))
        self.db.execute("INSERT INTO schema_migrations VALUES (1,?)", (now_iso(),))
        self.db.commit()

    def ingest_feedback(self, event: FeedbackEvent) -> bool:
        values = event.model_dump()
        values["payload_json"] = canonical_json(values.pop("payload"))
        columns = tuple(values)
        cursor = self.db.execute(
            f"INSERT OR IGNORE INTO feedback_events ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
            tuple(values[key] for key in columns))
        self.db.commit()
        return cursor.rowcount == 1

    def feedback(self, *, run_id: str | None = None) -> list[dict]:
        query, args = "SELECT * FROM feedback_events", ()
        if run_id:
            query += " WHERE run_id=?"; args = (run_id,)
        query += " ORDER BY created_at, id"
        rows = [dict(row) for row in self.db.execute(query, args)]
        for row in rows:
            row["payload"] = json.loads(row.pop("payload_json"))
        return rows

    def create_proposal(self, exemplar: Exemplar, rationale: str, feedback_ids: list[str]) -> str:
        draft = exemplar.model_dump(mode="json")
        digest = content_hash(draft)
        with self.db:
            self.db.execute("INSERT INTO proposals VALUES (?,?,?,?,?,?,?,?,?)", (
                exemplar.id, "exemplar_bank", "pending", exemplar.intent, exemplar.situation,
                canonical_json(draft), rationale, digest, now_iso()))
            self.db.executemany("INSERT INTO proposal_feedback VALUES (?,?)",
                                [(exemplar.id, fid) for fid in sorted(set(feedback_ids))])
        return exemplar.id

    def proposal(self, proposal_id: str) -> dict:
        row = self.db.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown proposal: {proposal_id}")
        result = dict(row); result["draft"] = json.loads(result.pop("draft_json"))
        result["feedback"] = [dict(item) for item in self.db.execute(
            "SELECT f.* FROM feedback_events f JOIN proposal_feedback pf ON f.id=pf.feedback_id WHERE pf.proposal_id=?",
            (proposal_id,))]
        for event in result["feedback"]:
            event["payload"] = json.loads(event.pop("payload_json"))
        result["review_decisions"] = [dict(item) for item in self.db.execute(
            "SELECT id,reviewer_id,decision,reason,reviewed_at AS created_at "
            "FROM review_decisions WHERE proposal_id=? ORDER BY reviewed_at,id", (proposal_id,))]
        return result

    def proposals(self, *, status: str | None = None) -> list[dict]:
        rows = self.db.execute("SELECT id,status,intent,situation,created_at FROM proposals" +
                               (" WHERE status=?" if status else " WHERE status!='superseded'") + " ORDER BY created_at,id",
                               ((status,) if status else ()))
        return [dict(row) for row in rows]

    def supersede_legacy(self, *, actor_id: str, reason: str) -> list[str]:
        """Retire template proposals; preserve immutable releases and review evidence."""
        if not actor_id.strip() or not reason.strip():
            raise ValueError("Actor and reason are required")
        legacy = [row["id"] for row in self.db.execute(
            "SELECT id,draft_json FROM proposals WHERE status!='superseded'")
            if not json.loads(row["draft_json"]).get("extractor_version")]
        if not legacy:
            return []
        # No old active release may silently keep serving the retired templates.
        active, _ = self._release(self.active_release_id())
        if active and set(active["exemplar_ids"]) & set(legacy):
            self.activate("baseline", actor_id, reason)
        with self.db:
            self.db.executemany("UPDATE proposals SET status='superseded' WHERE id=?",
                                [(item,) for item in legacy])
        return legacy

    def review(self, proposal_id: str, decision: str, reviewer_id: str, reason: str):
        if decision not in {"approve", "reject"} or not reviewer_id.strip() or not reason.strip():
            raise ValueError("Decision, trusted reviewer id, and reason are required")
        with self.db:
            proposal = self.db.execute("SELECT status,draft_json FROM proposals WHERE id=?",
                                       (proposal_id,)).fetchone()
            if proposal is None:
                raise KeyError(f"Unknown proposal: {proposal_id}")
            if proposal["status"] != "pending":
                raise ValueError(f"Proposal is {proposal['status']}, not pending")
            draft = json.loads(proposal["draft_json"])
            Exemplar.model_validate(draft)
            self.db.execute("UPDATE proposals SET status=? WHERE id=?",
                            ("approved" if decision == "approve" else "rejected", proposal_id))
            self.db.execute("INSERT INTO review_decisions VALUES (?,?,?,?,?,?)", (
                f"rev_{content_hash([proposal_id, decision, reviewer_id, now_iso()])[:16]}",
                proposal_id, reviewer_id, decision, reason, now_iso()))
            if decision == "approve":
                self.db.execute("INSERT INTO exemplars VALUES (?,?,?,?,?,?,?)", (
                    draft["id"], proposal_id, draft["intent"], canonical_json(draft["tags"]),
                    canonical_json(draft), content_hash(draft), now_iso()))

    def _release(self, release_id: str | None) -> tuple[dict | None, str | None]:
        if release_id in (None, "baseline"):
            return None, None
        row = self.db.execute("SELECT * FROM releases WHERE id=? OR version=?",
                              (release_id, release_id)).fetchone()
        if row is None:
            raise KeyError(f"Unknown release: {release_id}")
        manifest = json.loads(row["manifest_json"])
        if content_hash(manifest) != row["manifest_hash"]:
            raise ValueError("Release manifest hash validation failed")
        ReleaseManifest.model_validate(manifest)
        return manifest, row["id"]

    def create_release(self, version: str, proposal_ids: list[str], approved_by: str) -> dict:
        if not version.strip() or not approved_by.strip() or not proposal_ids:
            raise ValueError("Version, approved_by, and at least one approved proposal are required")
        exemplars = []
        for proposal_id in sorted(set(proposal_ids)):
            row = self.db.execute("SELECT p.status,e.example_json FROM proposals p JOIN exemplars e ON e.proposal_id=p.id WHERE p.id=?",
                                  (proposal_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise ValueError(f"Proposal is not approved and releasable: {proposal_id}")
            exemplars.append(Exemplar.model_validate_json(row["example_json"]))
        parent = self.active_release_id()
        created = now_iso()
        release_id = "rel_" + content_hash([version, [x.id for x in exemplars], created])[:16]
        manifest = ReleaseManifest(release_id=release_id, version=version,
            parent_release_id=parent, exemplar_ids=[x.id for x in exemplars],
            exemplars=exemplars, created_at=created, approved_by=approved_by).model_dump(mode="json")
        digest = content_hash(manifest)
        with self.db:
            self.db.execute("INSERT INTO releases VALUES (?,?,?,?,?,?,?)", (
                release_id, version, parent, canonical_json(manifest), digest, approved_by, created))
            self.db.executemany("INSERT INTO release_exemplars VALUES (?,?)",
                                [(release_id, x.id) for x in exemplars])
        return {"manifest": manifest, "manifest_hash": digest}

    def active_release_id(self) -> str | None:
        row = self.db.execute("SELECT release_id FROM active_release WHERE singleton=1").fetchone()
        return row[0] if row else None

    def activate(self, release_id: str | None, actor_id: str, reason: str):
        manifest, actual_id = self._release(release_id)
        if release_id not in (None, "baseline") and actual_id is None:
            raise ValueError("Existing release is required")
        if not actor_id.strip() or not reason.strip():
            raise ValueError("Actor and reason are required")
        if manifest:
            retired = {row[0] for row in self.db.execute(
                "SELECT id FROM proposals WHERE status='superseded'")}
            if retired.intersection(manifest["exemplar_ids"]):
                raise ValueError("Cannot activate a release containing superseded proposals")
        previous = self.active_release_id()
        with self.db:
            self.db.execute("UPDATE active_release SET release_id=? WHERE singleton=1", (actual_id,))
            self.db.execute("INSERT INTO activation_log VALUES (?,?,?,?,?,?)", (
                "act_" + content_hash([previous, actual_id, now_iso()])[:16], previous,
                actual_id, actor_id, reason, now_iso()))

    def pinned_release(self, release_id: str | None = None) -> tuple[str | None, dict | None]:
        selected = release_id if release_id is not None else self.active_release_id()
        manifest, actual_id = self._release(selected)
        return actual_id, manifest

