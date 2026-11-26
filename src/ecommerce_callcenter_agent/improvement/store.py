"""SQLite persistence for isolated C.5 feedback, proposals, and immutable releases."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ecommerce_callcenter_agent.improvement.models import (
    Exemplar, FeedbackEvent, KnowledgeGap, OperatorFeedback, ReleaseManifest,
)

#: Mọi migration tới số này được áp dụng khi mở store.
SCHEMA_VERSION = 3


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
        """Áp dụng những migration chưa chạy. Database đã ở v1 chỉ chạy phần còn thiếu."""
        self.db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        applied = {row[0] for row in self.db.execute("SELECT version FROM schema_migrations")}
        folder = Path(__file__).with_name("migrations")
        for migration in sorted(folder.glob("*.sql")):
            version = int(migration.name.split("_", 1)[0])
            if version in applied or version > SCHEMA_VERSION:
                continue
            self.db.executescript(migration.read_text(encoding="utf-8"))
            self.db.execute("INSERT INTO schema_migrations VALUES (?,?)", (version, now_iso()))
            self.db.commit()
        return max({*applied, *(0,)} | {SCHEMA_VERSION})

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

    # ------------------------------------------------- phản hồi của người vận hành

    def record_operator_feedback(self, feedback: OperatorFeedback) -> tuple[bool, dict]:
        """``(có phải bản ghi mới, hàng đang lưu)``. Gửi lại cùng nội dung không tạo bản mới."""
        values = feedback.model_dump()
        values["payload_json"] = canonical_json(values.pop("payload"))
        columns = tuple(values)
        with self.db:
            cursor = self.db.execute(
                f"INSERT OR IGNORE INTO operator_feedback ({','.join(columns)}) "
                f"VALUES ({','.join('?' for _ in columns)})",
                tuple(values[key] for key in columns))
            created = cursor.rowcount == 1
        row = self.db.execute("SELECT * FROM operator_feedback WHERE dedupe_key=?",
                              (feedback.dedupe_key,)).fetchone()
        return created, self._operator_row(row)

    @staticmethod
    def _operator_row(row) -> dict:
        if row is None:
            raise KeyError("operator feedback not found")
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def operator_feedback(self, *, source_type: str | None = None, kind: str | None = None,
                          status: str | None = None, conversation_id: str | None = None,
                          limit: int = 50, offset: int = 0) -> list[dict]:
        clauses, args = [], []
        for column, value in (("source_type", source_type), ("kind", kind),
                              ("status", status), ("conversation_id", conversation_id)):
            if value:
                clauses.append(f"{column}=?")
                args.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        args.extend((max(1, min(int(limit), 200)), max(0, int(offset))))
        rows = self.db.execute(
            f"SELECT * FROM operator_feedback{where} ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            args)
        return [self._operator_row(row) for row in rows]

    def operator_feedback_count(self, **filters) -> int:
        clauses, args = [], []
        for column in ("source_type", "kind", "status", "conversation_id"):
            value = filters.get(column)
            if value:
                clauses.append(f"{column}=?")
                args.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return self.db.execute(
            f"SELECT COUNT(*) FROM operator_feedback{where}", args).fetchone()[0]

    def one_operator_feedback(self, feedback_id: str) -> dict:
        return self._operator_row(self.db.execute(
            "SELECT * FROM operator_feedback WHERE id=?", (feedback_id,)).fetchone())

    def set_feedback_status(self, feedback_id: str, status: str) -> dict:
        if status not in ("pending", "triaged", "linked", "dismissed"):
            raise ValueError("unknown feedback status")
        with self.db:
            cursor = self.db.execute(
                "UPDATE operator_feedback SET status=?, updated_at=? WHERE id=?",
                (status, now_iso(), feedback_id))
        if cursor.rowcount != 1:
            raise KeyError("operator feedback not found")
        return self.one_operator_feedback(feedback_id)

    # --------------------------------------------------- thiếu hụt tri thức

    def upsert_gap(self, gap: KnowledgeGap, *, evidence: tuple[str, str] | None = None) -> dict:
        """Gom một lần báo vào đúng nhóm câu hỏi của nó.

        Cùng ``question_key`` thì tăng số lần gặp và nâng mức nghiêm trọng nếu lần này nặng
        hơn, chứ không tạo thêm một việc nữa cho người duyệt. Một gap đã xử lý xong mà gặp
        lại thì mở lại: bằng chứng nói rằng nó chưa thật sự được giải quyết.
        """
        severity_rank = {"low": 0, "medium": 1, "high": 2}
        with self.db:
            existing = self.db.execute(
                "SELECT * FROM knowledge_gaps WHERE question_key=?",
                (gap.question_key,)).fetchone()
            if existing is None:
                values = gap.model_dump()
                values["policy_source_refs_json"] = canonical_json(values.pop("policy_source_refs"))
                regression = values.pop("regression_case")
                values["regression_case_json"] = (canonical_json(regression)
                                                  if regression is not None else None)
                columns = tuple(values)
                self.db.execute(
                    f"INSERT INTO knowledge_gaps ({','.join(columns)}) "
                    f"VALUES ({','.join('?' for _ in columns)})",
                    tuple(values[key] for key in columns))
                gap_id = gap.id
            else:
                gap_id = existing["id"]
                severity = max((existing["severity"], gap.severity),
                               key=lambda value: severity_rank[value])
                status = "open" if existing["status"] in ("resolved", "dismissed") else existing["status"]
                self.db.execute(
                    "UPDATE knowledge_gaps SET occurrence_count=occurrence_count+1, severity=?, "
                    "status=?, last_seen_at=?, updated_at=? WHERE id=?",
                    (severity, status, gap.last_seen_at, now_iso(), gap_id))
            if evidence is not None:
                self.db.execute(
                    "INSERT OR IGNORE INTO gap_evidence(gap_id,source_kind,source_id,noted_at) "
                    "VALUES(?,?,?,?)", (gap_id, evidence[0], evidence[1], now_iso()))
        return self.gap(gap_id)

    def _gap_row(self, row) -> dict:
        if row is None:
            raise KeyError("knowledge gap not found")
        item = dict(row)
        item["policy_source_refs"] = json.loads(item.pop("policy_source_refs_json") or "[]")
        regression = item.pop("regression_case_json")
        item["regression_case"] = json.loads(regression) if regression else None
        item["evidence"] = [dict(evidence) for evidence in self.db.execute(
            "SELECT source_kind, source_id, noted_at FROM gap_evidence WHERE gap_id=? "
            "ORDER BY noted_at, source_id", (item["id"],))]
        return item

    def gap(self, gap_id: str) -> dict:
        return self._gap_row(self.db.execute(
            "SELECT * FROM knowledge_gaps WHERE id=?", (gap_id,)).fetchone())

    def gaps(self, *, status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
        where, args = ("", [])
        if status:
            where, args = " WHERE status=?", [status]
        args.extend((max(1, min(int(limit), 200)), max(0, int(offset))))
        rows = self.db.execute(
            f"SELECT * FROM knowledge_gaps{where} "
            "ORDER BY occurrence_count DESC, last_seen_at DESC LIMIT ? OFFSET ?", args)
        return [self._gap_row(row) for row in rows]

    def gap_count(self, *, status: str | None = None) -> int:
        if status:
            return self.db.execute("SELECT COUNT(*) FROM knowledge_gaps WHERE status=?",
                                   (status,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM knowledge_gaps").fetchone()[0]

    def resolve_gap(self, gap_id: str, *, status: str, resolved_by: str, note: str,
                    policy_source_refs: list[str], regression_case: dict | None) -> dict:
        """Người duyệt khép một gap, kèm nguồn chính thức và ca kiểm thử chống tái phạm."""
        if status not in ("sourcing", "resolved", "dismissed"):
            raise ValueError("unknown gap status")
        if status == "resolved" and not policy_source_refs:
            raise ValueError("a resolved gap needs at least one official source")
        with self.db:
            cursor = self.db.execute(
                "UPDATE knowledge_gaps SET status=?, resolved_by=?, resolution_note=?, "
                "policy_source_refs_json=?, regression_case_json=?, updated_at=? WHERE id=?",
                (status, resolved_by, note, canonical_json(policy_source_refs),
                 canonical_json(regression_case) if regression_case is not None else None,
                 now_iso(), gap_id))
        if cursor.rowcount != 1:
            raise KeyError("knowledge gap not found")
        return self.gap(gap_id)

    # ---------------------------------------------------------------- bài học

    def upsert_lesson(self, lesson: dict, *, evidence: tuple[str, str] | None = None) -> dict:
        """Gom một quan sát vào đúng bài học của nó.

        Cùng ``lesson_key`` thì tăng số lần gặp thay vì tạo thêm một việc nữa; một bài học
        đã thành kỹ năng mà gặp lại thì vẫn chỉ tăng số lần, vì kỹ năng đó còn phải qua
        release mới có hiệu lực — lần gặp lại là bằng chứng cho việc đó, không phải lỗi mới.
        """
        rank = {"low": 0, "medium": 1, "high": 2}
        with self.db:
            row = self.db.execute("SELECT * FROM lessons WHERE lesson_key=?",
                                  (lesson["lesson_key"],)).fetchone()
            if row is None:
                values = dict(lesson)
                values["applicability_json"] = canonical_json(values.pop("applicability"))
                values["exceptions_json"] = canonical_json(values.pop("exceptions"))
                columns = tuple(values)
                self.db.execute(
                    f"INSERT INTO lessons ({','.join(columns)}) "
                    f"VALUES ({','.join('?' for _ in columns)})",
                    tuple(values[key] for key in columns))
                lesson_id = lesson["id"]
            else:
                lesson_id = row["id"]
                risk = max((row["risk_level"], lesson["risk_level"]), key=lambda v: rank[v])
                self.db.execute(
                    "UPDATE lessons SET occurrence_count=occurrence_count+1, risk_level=?, "
                    "last_seen_at=?, updated_at=? WHERE id=?",
                    (risk, lesson["last_seen_at"], now_iso(), lesson_id))
            if evidence is not None:
                self.db.execute(
                    "INSERT OR IGNORE INTO lesson_evidence(lesson_id,source_kind,source_id,noted_at) "
                    "VALUES(?,?,?,?)", (lesson_id, evidence[0], evidence[1], now_iso()))
        return self.lesson(lesson_id)

    def _lesson_row(self, row) -> dict:
        if row is None:
            raise KeyError("lesson not found")
        item = dict(row)
        item["applicability"] = json.loads(item.pop("applicability_json") or "[]")
        item["exceptions"] = json.loads(item.pop("exceptions_json") or "[]")
        item["evidence"] = [dict(evidence) for evidence in self.db.execute(
            "SELECT source_kind, source_id, noted_at FROM lesson_evidence WHERE lesson_id=? "
            "ORDER BY noted_at, source_id", (item["id"],))]
        item["skills"] = self.skill_candidates(lesson_id=item["id"])
        return item

    def lesson(self, lesson_id: str) -> dict:
        return self._lesson_row(self.db.execute(
            "SELECT * FROM lessons WHERE id=?", (lesson_id,)).fetchone())

    def lessons(self, *, status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
        where, args = ("", [])
        if status:
            where, args = " WHERE status=?", [status]
        args.extend((max(1, min(int(limit), 200)), max(0, int(offset))))
        return [self._lesson_row(row) for row in self.db.execute(
            f"SELECT * FROM lessons{where} "
            "ORDER BY occurrence_count DESC, last_seen_at DESC LIMIT ? OFFSET ?", args)]

    def lesson_count(self, *, status: str | None = None) -> int:
        if status:
            return self.db.execute("SELECT COUNT(*) FROM lessons WHERE status=?",
                                   (status,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]

    def set_lesson_status(self, lesson_id: str, status: str) -> dict:
        if status not in ("open", "promoted", "dismissed"):
            raise ValueError("unknown lesson status")
        with self.db:
            cursor = self.db.execute("UPDATE lessons SET status=?, updated_at=? WHERE id=?",
                                     (status, now_iso(), lesson_id))
        if cursor.rowcount != 1:
            raise KeyError("lesson not found")
        return self.lesson(lesson_id)

    # ------------------------------------------------------- kỹ năng ứng viên

    def create_skill_candidate(self, candidate: dict) -> dict:
        values = dict(candidate)
        for field in ("trigger_conditions", "procedure", "constraints", "safety_checks"):
            values[f"{field}_json"] = canonical_json(values.pop(field))
        columns = tuple(values)
        with self.db:
            existing = self.db.execute(
                "SELECT * FROM skill_candidates WHERE lesson_id=? ORDER BY version DESC LIMIT 1",
                (candidate["lesson_id"],)).fetchone()
            if existing is not None and existing["status"] == "candidate":
                # Một bài học chỉ chờ duyệt một bản; đề xuất lại không tạo thêm việc.
                return self._skill_row(existing)
            if existing is not None:
                values["version"] = existing["version"] + 1
            self.db.execute(
                f"INSERT INTO skill_candidates ({','.join(columns)}) "
                f"VALUES ({','.join('?' for _ in columns)})",
                tuple(values[key] for key in columns))
            self.db.execute("UPDATE lessons SET status='promoted', updated_at=? WHERE id=?",
                            (now_iso(), candidate["lesson_id"]))
        return self.skill_candidate(candidate["id"])

    @staticmethod
    def _skill_row(row) -> dict:
        if row is None:
            raise KeyError("skill candidate not found")
        item = dict(row)
        for field in ("trigger_conditions", "procedure", "constraints", "safety_checks"):
            item[field] = json.loads(item.pop(f"{field}_json") or "[]")
        return item

    def skill_candidate(self, skill_id: str) -> dict:
        return self._skill_row(self.db.execute(
            "SELECT * FROM skill_candidates WHERE id=?", (skill_id,)).fetchone())

    def skill_candidates(self, *, status: str | None = None,
                         lesson_id: str | None = None) -> list[dict]:
        clauses, args = [], []
        for column, value in (("status", status), ("lesson_id", lesson_id)):
            if value:
                clauses.append(f"{column}=?")
                args.append(value)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return [self._skill_row(row) for row in self.db.execute(
            f"SELECT * FROM skill_candidates{where} ORDER BY created_at DESC, id", args)]

    def review_skill_candidate(self, skill_id: str, *, decision: str, reviewer_id: str,
                               note: str) -> dict:
        if decision not in ("approved", "rejected"):
            raise ValueError("unknown skill decision")
        if not reviewer_id.strip() or not note.strip():
            raise ValueError("reviewer and note are required")
        with self.db:
            current = self.skill_candidate(skill_id)
            if current["status"] != "candidate":
                raise ValueError("skill candidate is not pending review")
            self.db.execute(
                "UPDATE skill_candidates SET status=?, reviewed_by=?, review_note=?, updated_at=? "
                "WHERE id=?", (decision, reviewer_id, note, now_iso(), skill_id))
            if decision == "rejected":
                self.db.execute("UPDATE lessons SET status='open', updated_at=? WHERE id=?",
                                (now_iso(), current["lesson_id"]))
        return self.skill_candidate(skill_id)

    # ------------------------------------------------------------ thí nghiệm

    def create_experiment(self, experiment: dict) -> dict:
        columns = tuple(experiment)
        with self.db:
            self.db.execute(
                f"INSERT INTO experiments ({','.join(columns)}) "
                f"VALUES ({','.join('?' for _ in columns)})",
                tuple(experiment[key] for key in columns))
        return self.experiment(experiment["id"])

    def _experiment_row(self, row) -> dict:
        if row is None:
            raise KeyError("experiment not found")
        item = dict(row)
        gate = item.pop("quality_gate_json")
        item["quality_gate"] = json.loads(gate) if gate else None
        item["metrics"] = {"control": {}, "candidate": {}}
        item["sources"] = {}
        for metric in self.db.execute(
                "SELECT arm, metric, value, sample_size, source_ref FROM experiment_metrics "
                "WHERE experiment_id=? ORDER BY arm, metric", (item["id"],)):
            item["metrics"][metric["arm"]][metric["metric"]] = metric["value"]
            item["sources"][metric["arm"]] = metric["source_ref"]
        return item

    def experiment(self, experiment_id: str) -> dict:
        return self._experiment_row(self.db.execute(
            "SELECT * FROM experiments WHERE id=?", (experiment_id,)).fetchone())

    def experiments(self, *, status: str | None = None, limit: int = 50,
                    offset: int = 0) -> list[dict]:
        where, args = ("", [])
        if status:
            where, args = " WHERE status=?", [status]
        args.extend((max(1, min(int(limit), 200)), max(0, int(offset))))
        return [self._experiment_row(row) for row in self.db.execute(
            f"SELECT * FROM experiments{where} ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            args)]

    def experiment_count(self, *, status: str | None = None) -> int:
        if status:
            return self.db.execute("SELECT COUNT(*) FROM experiments WHERE status=?",
                                   (status,)).fetchone()[0]
        return self.db.execute("SELECT COUNT(*) FROM experiments").fetchone()[0]

    def record_experiment_arm(self, experiment_id: str, *, arm: str, metrics: dict,
                              source_ref: str, sample_size: int | None = None,
                              dataset_hash: str | None = None) -> dict:
        """Gắn số liệu thật của một nhánh, kèm tệp báo cáo đã sinh ra chúng."""
        if arm not in ("control", "candidate"):
            raise ValueError("unknown experiment arm")
        if not metrics:
            raise ValueError("an arm without metrics proves nothing")
        with self.db:
            self.experiment(experiment_id)
            self.db.executemany(
                "INSERT INTO experiment_metrics(experiment_id,arm,metric,value,sample_size,source_ref) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(experiment_id,arm,metric) DO UPDATE SET "
                "value=excluded.value, sample_size=excluded.sample_size, source_ref=excluded.source_ref",
                [(experiment_id, arm, metric, float(value), sample_size, source_ref)
                 for metric, value in metrics.items()])
            if dataset_hash:
                self.db.execute("UPDATE experiments SET dataset_hash=? WHERE id=?",
                                (dataset_hash, experiment_id))
            self.db.execute("UPDATE experiments SET status='running', updated_at=? WHERE id=? "
                            "AND status='pending'", (now_iso(), experiment_id))
        return self.experiment(experiment_id)

    def settle_experiment(self, experiment_id: str, *, gate: dict, status: str,
                          note: str | None = None) -> dict:
        if status not in ("completed", "failed"):
            raise ValueError("unknown experiment outcome")
        with self.db:
            cursor = self.db.execute(
                "UPDATE experiments SET status=?, quality_gate_json=?, note=COALESCE(?,note), "
                "updated_at=? WHERE id=?",
                (status, canonical_json(gate), note, now_iso(), experiment_id))
        if cursor.rowcount != 1:
            raise KeyError("experiment not found")
        return self.experiment(experiment_id)

    # ------------------------------------------- đọc exemplar và bản phát hành

    def exemplars(self, *, limit: int = 50, offset: int = 0) -> list[dict]:
        """Ví dụ đã được duyệt, kèm release đang chứa nó và trạng thái đang dùng hay chưa."""
        active = self.active_release_id()
        rows = self.db.execute(
            "SELECT e.id, e.proposal_id, e.intent, e.tags_json, e.example_json, e.created_at, "
            "p.situation, p.rationale, p.status AS proposal_status "
            "FROM exemplars e JOIN proposals p ON p.id = e.proposal_id "
            "ORDER BY e.created_at DESC, e.id LIMIT ? OFFSET ?",
            (max(1, min(int(limit), 200)), max(0, int(offset))))
        out = []
        for row in rows:
            item = dict(row)
            item["tags"] = json.loads(item.pop("tags_json") or "[]")
            item["example"] = json.loads(item.pop("example_json") or "{}")
            releases = [dict(release) for release in self.db.execute(
                "SELECT r.id, r.version FROM release_exemplars x JOIN releases r ON r.id=x.release_id "
                "WHERE x.exemplar_id=? ORDER BY r.created_at", (item["id"],))]
            item["releases"] = releases
            item["in_active_release"] = any(release["id"] == active for release in releases)
            out.append(item)
        return out

    def exemplar_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM exemplars").fetchone()[0]

    def releases(self, *, limit: int = 20) -> list[dict]:
        active = self.active_release_id()
        rows = self.db.execute(
            "SELECT id, version, parent_release_id, approved_by, created_at FROM releases "
            "ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit), 100)),))
        out = []
        for row in rows:
            item = dict(row)
            item["is_active"] = item["id"] == active
            item["exemplar_count"] = self.db.execute(
                "SELECT COUNT(*) FROM release_exemplars WHERE release_id=?",
                (item["id"],)).fetchone()[0]
            out.append(item)
        return out

    def activation_history(self, *, limit: int = 20) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            "SELECT id, from_release_id, to_release_id, actor_id, reason, created_at "
            "FROM activation_log ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 100)),))]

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

