"""Focused regression tests for R02: Skill Release Bridge (candidate -> review -> release -> runtime)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from types import SimpleNamespace

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.errors import ApiError
from ecommerce_callcenter_agent.api import improvement as api_improvement
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.improvement.cli import main as cli_main
from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal
from ecommerce_callcenter_agent.improvement.lessons import (
    SKILL_TRUST_BOUNDARY,
    promotion_review,
    retrieve_skills,
    skill_candidate_from_lesson,
)
from ecommerce_callcenter_agent.improvement.models import (
    ApprovedSkill,
    EvidenceRef,
    Exemplar,
    FeedbackEvent,
    ReleaseManifest,
)
from ecommerce_callcenter_agent.improvement.service import ImprovementService
from ecommerce_callcenter_agent.improvement.store import (
    ImprovementStore,
    canonical_json,
    content_hash,
    now_iso,
)


def _make_exemplar(exemplar_id: str = "ex_price_01", intent: str = "price_objection") -> Exemplar:
    return Exemplar(
        id=exemplar_id,
        intent=intent,
        tags=[intent, "gia"],
        situation="Khách hàng băn khoăn về giá cao trước khi quyết định.",
        customer_utterance_pattern="Giá này cao quá, mình còn cân nhắc.",
        agent_response_pattern="Em xác nhận nhu cầu và kiểm tra ưu đãi hiện hành bằng công cụ.",
        strategy=["Xác nhận nhu cầu thực tế trước khi báo giá."],
        guardrails=["Không hứa giảm giá ngoài chương trình hiện hành."],
        source_refs=[
            EvidenceRef(
                run_id="dev-run-1",
                scenario_id="DEV-01",
                call="call_1",
                turn=1,
                evidence_ref="trace#DEV-01/call_1/turn/1",
            )
        ],
        extractor_version="c5-exemplar-extractor-v2",
    )


def _seed_approved_proposal(store: ImprovementStore, exemplar_id: str = "ex_price_01") -> str:
    event = FeedbackEvent(
        id=f"fb_{exemplar_id}",
        source_type="auto_eval",
        run_id="dev-run-1",
        scenario_id="DEV-01",
        call="call_1",
        turn=1,
        signal_name="task_success",
        signal_value="pass",
        evidence_ref="trace#DEV-01/call_1",
        dedupe_key=f"dedupe_{exemplar_id}",
        created_at=now_iso(),
    )
    store.ingest_feedback(event)
    exemplar = _make_exemplar(exemplar_id=exemplar_id)
    proposal_id = store.create_proposal(exemplar, "Verified passing call", [event.id])
    store.review(proposal_id, "approve", "qa-reviewer", "Safe and grounded exemplar")
    return proposal_id


def _seed_promotable_lesson(store: ImprovementStore, *, kind: str = "repeat_question") -> dict:
    for idx in (1, 2):
        record_operator_signal(
            store,
            {
                "kind": kind,
                "source_type": "staff",
                "severity": "medium",
                "reporter_id": f"staff-{idx:02d}",
                "description": f"Khách phải nhắc lại diện tích phòng ở lượt trước (lần {idx}).",
                "expected_behavior": "Đọc Call Brief và hồ sơ trước khi hỏi lại thông tin.",
            },
        )
    return store.lessons()[0]


def _make_return_deadline_candidate(lesson_id: str, skill_id: str = "skill_return_deadline_01") -> dict:
    stamp = now_iso()
    return {
        "id": skill_id,
        "lesson_id": lesson_id,
        "name": "moc-ngay-cho-han-doi-tra",
        "description": "Chỉ kết luận còn hạn hay quá hạn đổi/trả khi mốc ngày đến từ công cụ, không từ lời khách",
        "trigger_conditions": [
            "Khách hỏi yêu cầu đổi/trả còn hiệu lực hay đã quá hạn",
            "Khách hoặc hội thoại nêu một mốc ngày (ngày mua, ngày nhận, ngày gửi yêu cầu)",
            "Khách xin ngoại lệ vì lý do vận chuyển hoặc xử lý chậm",
        ],
        "procedure": [
            "Xác định mốc tính hạn theo tài liệu DT-01: đếm 7 ngày từ ngày ký nhận trên đơn vận chuyển.",
            "Chỉ kết luận còn hạn hay quá hạn khi kết quả công cụ nêu rõ ngày ký nhận của đơn.",
            "Nếu thiếu ngày ký nhận từ công cụ, nói rõ dữ kiện đang thiếu và hẹn xác minh theo PB-05.",
        ],
        "constraints": [
            "Hướng dẫn cách xác định căn cứ, không phải nguồn sự thật về giá, tồn kho hay đơn hàng.",
            "Không thay đổi guardrail, quyền gọi công cụ hay quy trình duyệt.",
            "Không tự tạo ngoại lệ vượt thời hạn chính sách.",
        ],
        "safety_checks": {
            "generalisable": True,
            "has_applicability": True,
            "no_personal_data": True,
            "no_guardrail_change": True,
            "no_name_conflict": True,
            "root_cause_known": True,
        },
        "version": 1,
        "status": "candidate",
        "created_at": stamp,
        "updated_at": stamp,
    }


class SkillReleaseLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "improvement.sqlite3"
        self.store = ImprovementStore(self.db_path)

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_candidate_and_rejected_skills_are_refused_until_human_approval(self):
        lesson = _seed_promotable_lesson(self.store)
        review = promotion_review(lesson, existing_skill_names=set())
        self.assertTrue(review["passed"], review["failed"])
        candidate = self.store.create_skill_candidate(skill_candidate_from_lesson(lesson, review))
        self.assertEqual(candidate["status"], "candidate")
        self.assertEqual(candidate["releases"], [])
        self.assertFalse(candidate["in_active_release"])

        # 1. Unapproved ('candidate') skill MUST fail create_release.
        with self.assertRaises(ValueError):
            self.store.create_release("c5-skill-unapproved", [], "qa-lead", skill_ids=[candidate["id"]])

        # 2. Rejected skill MUST fail create_release and reopen lesson.
        rejected = self.store.review_skill_candidate(
            candidate["id"], decision="rejected", reviewer_id="qa-lead", note="Cần cụ thể hoá điều kiện."
        )
        self.assertEqual(rejected["status"], "rejected")
        self.assertEqual(self.store.lesson(lesson["id"])["status"], "open")
        with self.assertRaises(ValueError):
            self.store.create_release("c5-skill-rejected", [], "qa-lead", skill_ids=[candidate["id"]])

        # 3. Unknown skill ID or empty release MUST fail create_release.
        with self.assertRaises(ValueError):
            self.store.create_release("c5-skill-missing", [], "qa-lead", skill_ids=["skill_nonexistent"])
        with self.assertRaises(ValueError):
            self.store.create_release("c5-empty", [], "qa-lead", skill_ids=[])

        # 4. Re-promote (v2), approve, and package into an immutable release.
        v2_draft = _make_return_deadline_candidate(lesson["id"], skill_id="skill_deadline_v2")
        v2 = self.store.create_skill_candidate(v2_draft)
        self.assertEqual(v2["version"], 2)
        self.assertEqual(v2["status"], "candidate")
        approved = self.store.review_skill_candidate(
            v2["id"], decision="approved", reviewer_id="qa-lead", note="Đúng căn cứ DT-01 và PB-05."
        )
        self.assertEqual(approved["status"], "approved")

        created = self.store.create_release("c5-skill-v1", [], "qa-lead", skill_ids=[v2["id"]])
        manifest = created["manifest"]
        self.assertEqual(manifest["exemplar_ids"], [])
        self.assertEqual(manifest["skill_ids"], [v2["id"]])
        self.assertEqual(len(manifest["skills"]), 1)
        self.assertEqual(content_hash(manifest), created["manifest_hash"])
        ReleaseManifest.model_validate(manifest)

        # Linkage table is populated and immutable against UPDATE/DELETE.
        linked = self.store.db.execute(
            "SELECT release_id, skill_id FROM release_skills WHERE release_id=?",
            (manifest["release_id"],),
        ).fetchall()
        self.assertEqual([(r[0], r[1]) for r in linked], [(manifest["release_id"], v2["id"])])
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.db.execute("DELETE FROM release_skills WHERE skill_id=?", (v2["id"],))
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.db.execute(
                "UPDATE release_skills SET skill_id='tampered' WHERE release_id=?",
                (manifest["release_id"],),
            )

        # Visibility on store.releases() and store.skill_candidates() before & after activation.
        rel_summary = self.store.releases()[0]
        self.assertEqual(rel_summary["exemplar_count"], 0)
        self.assertEqual(rel_summary["skill_count"], 1)
        self.assertEqual(rel_summary["skill_ids"], [v2["id"]])
        self.assertFalse(rel_summary["is_active"])
        self.assertFalse(self.store.skill_candidate(v2["id"])["in_active_release"])

        self.store.activate("c5-skill-v1", "release-mgr", "Activate reviewed deadline skill")
        skill_after = self.store.skill_candidate(v2["id"])
        self.assertTrue(skill_after["in_active_release"])
        self.assertEqual(skill_after["releases"], [{"id": manifest["release_id"], "version": "c5-skill-v1"}])

    def test_backward_compatible_exemplar_releases_and_legacy_manifest_json(self):
        proposal_id = _seed_approved_proposal(self.store, "ex_legacy_01")
        # Positional 3-arg signature remains 100% compatible.
        rel1 = self.store.create_release("v1-exemplar-only", [proposal_id], "qa-reviewer")
        self.assertEqual(rel1["manifest"]["exemplar_ids"], [proposal_id])
        self.assertEqual(rel1["manifest"]["skill_ids"], [])
        self.assertEqual(rel1["manifest"]["skills"], [])

        # Simulate a pre-R02 row in SQLite whose manifest_json had no skill_ids / skills keys at all.
        legacy_manifest = {
            "release_id": "rel_pre_r02_0001",
            "version": "v0-legacy-json",
            "parent_release_id": None,
            "exemplar_ids": [proposal_id],
            "exemplars": [self.store.exemplars()[0]["example"]],
            "created_at": "2026-11-20T00:00:00+00:00",
            "approved_by": "legacy-op",
        }
        legacy_hash = content_hash(legacy_manifest)
        with self.store.db:
            self.store.db.execute(
                "INSERT INTO releases VALUES (?,?,?,?,?,?,?)",
                (
                    legacy_manifest["release_id"],
                    legacy_manifest["version"],
                    None,
                    canonical_json(legacy_manifest),
                    legacy_hash,
                    legacy_manifest["approved_by"],
                    legacy_manifest["created_at"],
                ),
            )
            self.store.db.executemany(
                "INSERT INTO release_exemplars VALUES (?,?)",
                [(legacy_manifest["release_id"], proposal_id)],
            )

        actual_id, loaded = self.store.pinned_release("v0-legacy-json")
        self.assertEqual(actual_id, "rel_pre_r02_0001")
        self.assertEqual(loaded["exemplar_ids"], [proposal_id])
        self.assertEqual(loaded["skill_ids"], [])
        self.assertEqual(loaded["skills"], [])

        service = ImprovementService(self.store, "v0-legacy-json")
        block, ids = service.retrieve_for_turn("Giá này cao quá, mình đang cân nhắc")
        self.assertEqual(ids, [proposal_id])
        self.assertIn("APPROVED CONVERSATION EXAMPLES", block)

    def test_skill_only_mixed_retrieval_and_rollback_to_prior_or_baseline(self):
        proposal_id = _seed_approved_proposal(self.store, "ex_price_mix")
        lesson = _seed_promotable_lesson(self.store)
        candidate = self.store.create_skill_candidate(
            _make_return_deadline_candidate(lesson["id"], skill_id="skill_deadline_mix")
        )
        self.store.review_skill_candidate(
            candidate["id"], decision="approved", reviewer_id="qa-01", note="Approved for release"
        )

        # Release 1: exemplar only.
        r1 = self.store.create_release("c5-r1-exemplar", [proposal_id], "qa-01")
        self.store.activate("c5-r1-exemplar", "ops-01", "Deploy r1")

        # Release 2: skill only (parent = r1).
        r2 = self.store.create_release("c5-r2-skill", [], "qa-01", skill_ids=[candidate["id"]])
        self.assertEqual(r2["manifest"]["parent_release_id"], r1["manifest"]["release_id"])

        # Release 3: mixed (exemplar + skill).
        r3 = self.store.create_release(
            "c5-r3-mixed", [proposal_id], "qa-01", skill_ids=[candidate["id"]]
        )

        # Pinned skill-only service: matches return-deadline turns (accented & unaccented), ignores unrelated turns.
        skill_service = ImprovementService(self.store, "c5-r2-skill")
        s_block, s_ids = skill_service.retrieve_for_turn(
            "Yêu cầu đổi của anh tiếp nhận ngày 16/10, đã quá 7 ngày từ lúc nhận chưa?"
        )
        self.assertEqual(s_ids, [candidate["id"]])
        self.assertIn(SKILL_TRUST_BOUNDARY, s_block)
        self.assertIn("tool/policy truth takes precedence", s_block)
        self.assertIn("moc-ngay-cho-han-doi-tra", s_block)
        self.assertIn("Khi áp dụng (Trigger):", s_block)
        self.assertIn("Quy trình thực hiện (Procedure):", s_block)
        self.assertIn("Ràng buộc an toàn (Constraints):", s_block)

        unaccented_block, unaccented_ids = skill_service.retrieve_for_turn(
            "cho anh hoi don nay con han doi tra khong shop"
        )
        self.assertEqual(unaccented_ids, [candidate["id"]])
        self.assertIsNotNone(unaccented_block)

        # Homograph & unrelated turns must NOT falsely trigger the skill.
        for unrelated in (
            "Tôi muốn kiểm tra kích thước áo màu đen",
            "Giá này cao quá, mình đang cân nhắc",
            "Chào shop, tư vấn nồi chiên không dầu cho gia đình 4 người",
            "",
        ):
            with self.subTest(unrelated=unrelated):
                self.assertEqual(skill_service.retrieve_for_turn(unrelated), (None, []))

        # Mixed release service:
        mixed_service = ImprovementService(self.store, r3["manifest"]["release_id"])
        # 1) Turn matching exemplar only
        ex_only_block, ex_only_ids = mixed_service.retrieve_for_turn("Giá này cao quá")
        self.assertEqual(ex_only_ids, [proposal_id])
        self.assertIn("APPROVED CONVERSATION EXAMPLES", ex_only_block)
        self.assertNotIn("HƯỚNG DẪN KỸ NĂNG ĐÃ DUYỆT", ex_only_block)

        # 2) Turn matching skill only (policy/support intent -> infer_intent == 'other', exemplar skipped)
        sk_only_block, sk_only_ids = mixed_service.retrieve_for_turn(
            "Cho mình hỏi đơn nhận hôm 16/10 còn hạn đổi trả không?"
        )
        self.assertEqual(sk_only_ids, [candidate["id"]])
        self.assertIn("HƯỚNG DẪN KỸ NĂNG ĐÃ DUYỆT", sk_only_block)
        self.assertNotIn("APPROVED CONVERSATION EXAMPLES", sk_only_block)

        # 3) Turn matching BOTH exemplar (price_objection, no 'đổi trả' support regex keyword) and skill
        both_block, both_ids = mixed_service.retrieve_for_turn(
            "Giá cao quá, đơn giao chậm anh xin ngoại lệ vận chuyển được không?"
        )
        self.assertEqual(both_ids, [proposal_id, candidate["id"]])
        self.assertIn("APPROVED CONVERSATION EXAMPLES", both_block)
        self.assertIn("HƯỚNG DẪN KỸ NĂNG ĐÃ DUYỆT", both_block)

        # Activate r3 -> active service serves r3; rollback to r1 -> serves only exemplar; rollback to baseline -> (None, []).
        self.store.activate("c5-r3-mixed", "ops-01", "Promote mixed v3")
        active_v3 = ImprovementService(self.store)
        self.assertEqual(active_v3.release_id, r3["manifest"]["release_id"])
        self.assertEqual(
            active_v3.retrieve_for_turn("Đơn này còn hạn đổi trả không?")[1],
            [candidate["id"]],
        )

        # Rollback to prior release r1 (exemplar-only)
        self.store.activate(r1["manifest"]["release_id"], "ops-01", "Rollback to r1")
        active_r1 = ImprovementService(self.store)
        self.assertEqual(active_r1.release_id, r1["manifest"]["release_id"])
        self.assertEqual(active_r1.retrieve_for_turn("Đơn này còn hạn đổi trả không?"), (None, []))
        self.assertEqual(active_r1.retrieve_for_turn("Giá này cao quá")[1], [proposal_id])
        self.assertFalse(self.store.skill_candidate(candidate["id"])["in_active_release"])

        # Rollback to baseline
        self.store.activate("baseline", "ops-01", "Full rollback to baseline")
        self.assertIsNone(self.store.active_release_id())
        baseline_service = ImprovementService(self.store)
        self.assertIsNone(baseline_service.release_id)
        self.assertEqual(baseline_service.retrieve_for_turn("Giá này cao quá"), (None, []))
        self.assertEqual(
            baseline_service.retrieve_for_turn("Đơn này còn hạn đổi trả không?"),
            (None, []),
        )

    def test_deterministic_skill_ranking_orders_stronger_match_first(self):
        s1 = ApprovedSkill(
            id="skill_a_handoff",
            lesson_id="lesson_1",
            name="chuyen-nhan-vien",
            description="Chuyển nhân viên khi khách yêu cầu gặp người",
            trigger_conditions=["Khách yêu cầu gặp người tư vấn trực tiếp"],
            procedure=["Tóm tắt bối cảnh rồi chuyển nhân viên phụ trách."],
            constraints=["Không tự ý hứa hẹn ngoài thẩm quyền."],
            reviewed_by="qa",
            review_note="ok",
            created_at="2026-11-28T00:00:00+00:00",
            updated_at="2026-11-28T00:00:00+00:00",
        )
        s2 = ApprovedSkill(
            id="skill_b_deadline",
            lesson_id="lesson_2",
            name="moc-ngay-doi-tra",
            description="Xác minh ngày ký nhận trước khi kết luận quá hạn đổi trả",
            trigger_conditions=["Khách hỏi còn hạn đổi trả hay đã quá hạn"],
            procedure=["Kiểm tra ngày ký nhận từ công cụ trước khi kết luận."],
            constraints=["Không thay đổi guardrail."],
            reviewed_by="qa",
            review_note="ok",
            created_at="2026-11-28T00:00:00+00:00",
            updated_at="2026-11-28T00:00:00+00:00",
        )
        matched = retrieve_skills([s1, s2], "Đơn này còn hạn đổi trả hay quá hạn rồi?")
        self.assertEqual([item.id for item in matched], ["skill_b_deadline"])


class CliAndApiReleaseBridgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "improvement.sqlite3"
        self.app = create_app(Settings(improvement_db=self.db_path))
        self.request = SimpleNamespace(app=self.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_cli_skill_promote_approve_release_activate_status_and_rollback(self):
        with ImprovementStore(self.db_path) as store:
            lesson = _seed_promotable_lesson(store)
            lesson_id = lesson["id"]

        buf = StringIO()
        with redirect_stdout(buf):
            self.assertEqual(
                cli_main(["--db", str(self.db_path), "skill", "promote", lesson_id]),
                0,
            )
        promoted = json.loads(buf.getvalue())
        skill_id = promoted["id"]
        self.assertEqual(promoted["status"], "candidate")

        # Unapproved skill release via CLI must raise ValueError.
        with self.assertRaises(ValueError):
            cli_main([
                "--db", str(self.db_path),
                "release", "create", "cli-bad",
                "--approved-skills", skill_id,
                "--approved-by", "cli-qa",
            ])

        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "skill", "approve", skill_id,
                    "--reviewer", "cli-qa",
                    "--note", "Đã đối chiếu bằng chứng trace.",
                ]),
                0,
            )
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "release", "create", "cli-skill-v1",
                    "--approved-skills", skill_id,
                    "--approved-by", "cli-qa",
                ]),
                0,
            )
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "release", "activate", "cli-skill-v1",
                    "--actor", "cli-ops",
                    "--reason", "Kích hoạt kỹ năng đã duyệt",
                ]),
                0,
            )
            self.assertEqual(
                cli_main(["--db", str(self.db_path), "release", "status"]),
                0,
            )
            self.assertEqual(
                cli_main([
                    "--db", str(self.db_path),
                    "release", "rollback", "--to", "baseline",
                    "--actor", "cli-ops",
                    "--reason", "Hoàn tất kiểm thử CLI",
                ]),
                0,
            )

        with ImprovementStore(self.db_path) as store:
            self.assertIsNone(store.active_release_id())
            releases = store.releases()
            self.assertEqual(len(releases), 1)
            self.assertEqual(releases[0]["version"], "cli-skill-v1")
            self.assertEqual(releases[0]["skill_count"], 1)
            self.assertEqual(releases[0]["skill_ids"], [skill_id])

    def test_api_skill_release_and_activation_keep_openapi_contract_intact(self):
        # OpenAPI schema must gain zero new operations from R02 routes, while routes are mounted.
        schema = self.app.openapi()
        self.assertIn("get", schema["paths"]["/improvement/releases"])
        self.assertNotIn("post", schema["paths"]["/improvement/releases"])
        self.assertNotIn("/improvement/releases/activate", schema["paths"])
        route_methods = {
            (getattr(route, "path", None), method)
            for route in api_improvement.router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/improvement/releases", "POST"), route_methods)
        self.assertIn(("/improvement/releases/activate", "POST"), route_methods)

        # Empty release payload is rejected by Pydantic model validation.
        with self.assertRaises(ValueError):
            api_improvement.ReleaseCreateInput(version="api-empty", approved_by="qa-api")

        # Create 2 feedback occurrences -> promote lesson -> review skill -> create & activate release via API handlers.
        lesson_id = None
        for idx in (1, 2):
            created_fb = api_improvement.create_feedback(
                self.request,
                api_improvement.OperatorFeedbackInput(
                    kind="repeat_question",
                    reporter_id=f"sale-{idx}",
                    severity="medium",
                    description=f"Khách phải nhắc lại thông tin ở lượt trước (ca {idx}).",
                ),
            )
            lesson_id = created_fb["lesson"]["id"]

        promoted = api_improvement.promote_lesson(self.request, lesson_id)
        skill_id = promoted["skill"]["id"]
        self.assertEqual(promoted["skill"]["status"], "candidate")

        # Unapproved skill cannot be packaged via POST /improvement/releases (409 ApiError).
        with self.assertRaises(ApiError) as ctx:
            api_improvement.create_release(
                self.request,
                api_improvement.ReleaseCreateInput(
                    version="api-v1",
                    skill_ids=[skill_id],
                    approved_by="qa-api",
                ),
            )
        self.assertEqual(ctx.exception.status_code, 409)

        reviewed = api_improvement.review_skill(
            self.request,
            skill_id,
            api_improvement.SkillReviewInput(
                decision="approved",
                reviewer_id="qa-api",
                note="Đạt toàn bộ cổng an toàn.",
            ),
        )
        self.assertEqual(reviewed["skill"]["status"], "approved")

        released = api_improvement.create_release(
            self.request,
            api_improvement.ReleaseCreateInput(
                version="api-v1",
                skill_ids=[skill_id],
                approved_by="qa-api",
            ),
        )
        release_id = released["release"]["release_id"]
        self.assertEqual(released["release"]["skill_ids"], [skill_id])

        activation = api_improvement.ReleaseActivateInput(
            release_id="api-v1", actor_id="ops-api", reason="Triển khai bản phát hành kỹ năng v1",
        )
        with self.assertRaises(api_improvement.ApiError) as blocked:
            api_improvement.activate_release(self.request, activation)
        self.assertEqual(blocked.exception.status_code, 409)
        experiment_id = api_improvement.create_experiment(
            self.request, api_improvement.ExperimentInput(
                name="Kiểm tra kỹ năng", candidate_release=release_id,
                dataset_id=api_improvement.EVALUATION_DATASET, model="fast", created_by="qa-api",
            ),
        )["experiment"]["id"]
        with ImprovementStore(self.db_path) as store:
            store.complete_evaluation(
                experiment_id, metrics={"control": {"task_success_rate": 0.8},
                                        "candidate": {"task_success_rate": 1.0}},
                source="test/report.json", sample_size=8, dataset_hash="test-snapshot",
                gate={"status": "pass", "suite": {"total": 8}},
            )
        activated = api_improvement.activate_release(
            self.request, activation,
        )
        self.assertEqual(activated["active_release"], release_id)

        listed = api_improvement.list_releases(self.request, limit=20)
        self.assertEqual(listed["active_release"], release_id)
        self.assertEqual(listed["releases"][0]["skill_count"], 1)
        self.assertTrue(listed["approved_skills"][0]["in_active_release"])

        lessons_listed = api_improvement.list_lessons(self.request, status=None, limit=50, offset=0)
        self.assertEqual(len(lessons_listed["approved_skills"]), 1)

        rolled_back = api_improvement.activate_release(
            self.request,
            api_improvement.ReleaseActivateInput(
                release_id="baseline",
                actor_id="ops-api",
                reason="Quay lui về baseline sau kiểm tra",
            ),
        )
        self.assertIsNone(rolled_back["active_release"])


if __name__ == "__main__":
    unittest.main()
