"""C.5 · Reflection (bài học → kỹ năng) và A/B kịch bản, hai cơ chế M2 của đề bài.

Đề bài: *"M2 Reflection — sau mỗi cuộc gọi, agent tự viết bài học rút ra có cấu trúc, được
kiểm tra rồi mới ghi vào bộ nhớ"* và *"M2 A/B test kịch bản — chạy song song 2 biến thể,
so sánh, giữ cái tốt hơn"*, kèm *"chống việc hệ thống học nhầm rằng 'hứa đại cho khách chốt
đơn' là chiến lược tốt"* và *"cơ chế quay lui khi chỉ số tụt"*.

Bốn mệnh đề được kiểm ở đây: bài học rút ra từ bằng chứng chứ không từ câu chữ ngẫu nhiên;
không bài học nào tự thành kỹ năng; một kỹ năng nới guardrail hoặc hứa thêm với khách bị
chặn; và một bản ứng viên làm chỉ số tụt thì không qua được cổng chất lượng.
"""
import json
from pathlib import Path
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.improvement.feedback import record_operator_signal
from ecommerce_callcenter_agent.improvement.lessons import (
    lesson_from_feedback, promotion_review, skill_candidate_from_lesson,
)
from ecommerce_callcenter_agent.improvement.quality_gate import evaluate
from ecommerce_callcenter_agent.improvement.store import ImprovementStore

#: Vòng C.5 thật của dự án, trên 65 kịch bản: hallucination giá giảm, nhưng TSR và RQR tụt.
HISTORIC_CONTROL = {"task_success_rate": 10 / 65, "repeat_question_rate": 0.059,
                    "context_carryover_rate": 0.210,
                    "price_promo_hallucination_rate": 0.344, "guardrail_violation_rate": 0.0}
HISTORIC_CANDIDATE = {"task_success_rate": 6 / 65, "repeat_question_rate": 0.100,
                      "context_carryover_rate": 0.205,
                      "price_promo_hallucination_rate": 0.255, "guardrail_violation_rate": 0.0}


class LessonDerivationTests(unittest.TestCase):
    """Một bài học là một thói quen cần sửa, không phải một lần gặp."""

    @staticmethod
    def feedback(**overrides):
        base = {"kind": "repeat_question", "rating": None, "severity": "medium",
                "description": "Khách phải nhắc lại diện tích phòng dù đã nói ở lượt trước.",
                "expected_behavior": None, "payload": {}, "created_at": "2026-11-27T00:00:00+00:00"}
        return {**base, **overrides}

    def test_a_repeated_question_becomes_a_memory_lesson(self):
        lesson = lesson_from_feedback(self.feedback())
        self.assertEqual(lesson["root_cause"], "memory_usage_failure")
        self.assertIn("hỏi lại", lesson["title"].lower())
        self.assertTrue(lesson["applicability"])
        self.assertEqual(lesson["status"], "open")

    def test_two_reports_of_the_same_habit_are_one_lesson(self):
        first = lesson_from_feedback(self.feedback())
        second = lesson_from_feedback(self.feedback(
            description="Khách phải nhắc lại ngân sách, agent hỏi lại lần nữa."))
        self.assertEqual(first["id"], second["id"])

    def test_a_different_failure_is_a_different_lesson(self):
        memory = lesson_from_feedback(self.feedback())
        reasoning = lesson_from_feedback(self.feedback(
            kind="wrong_answer", description="Agent nói sai chính sách đổi trả."))
        self.assertNotEqual(memory["id"], reasoning["id"])
        self.assertEqual(reasoning["root_cause"], "reasoning_failure")

    def test_what_does_not_produce_a_lesson(self):
        cases = {
            "khen gợi ý": self.feedback(kind="answer_rating", rating="up"),
            "thiếu tài liệu": self.feedback(kind="knowledge_gap"),
            "mô tả trống": self.feedback(description="   "),
        }
        for name, item in cases.items():
            with self.subTest(case=name):
                self.assertIsNone(lesson_from_feedback(item))

    def test_a_thumbs_down_does_produce_one(self):
        lesson = lesson_from_feedback(self.feedback(
            kind="answer_rating", rating="down", description="Gợi ý chưa hợp tình huống."))
        self.assertEqual(lesson["root_cause"], "tone_or_style")

    def test_the_reporters_own_expectation_wins_over_the_template(self):
        lesson = lesson_from_feedback(self.feedback(
            expected_behavior="Đọc Call Brief trước khi hỏi diện tích."))
        self.assertEqual(lesson["expected_behavior"], "Đọc Call Brief trước khi hỏi diện tích.")


class PromotionGateTests(unittest.TestCase):
    """Không bài học nào tự thành kỹ năng; cổng nào trượt thì nói rõ cổng đó."""

    @staticmethod
    def lesson(**overrides):
        base = {"id": "lesson_x", "title": "Không hỏi lại thông tin khách đã cung cấp",
                "problem": "Khách phải nhắc lại diện tích phòng.",
                "expected_behavior": "Đọc Call Brief trước khi hỏi.",
                "recommended_action": "Dùng dữ kiện đã xác nhận.",
                "applicability": ["Khách quay lại"], "exceptions": [],
                "occurrence_count": 2, "risk_level": "medium",
                "root_cause": "memory_usage_failure"}
        return {**base, **overrides}

    def test_a_well_evidenced_lesson_passes_every_gate(self):
        review = promotion_review(self.lesson(), existing_skill_names=set())
        self.assertTrue(review["passed"], review["failed"])
        self.assertEqual(review["skill_name"], "khong-hoi-lai-thong-tin")

    def test_one_sighting_is_not_a_rule_yet(self):
        review = promotion_review(self.lesson(occurrence_count=1), existing_skill_names=set())
        self.assertIn("generalisable", review["failed"])
        # Trừ khi nó nghiêm trọng: một lần cũng đủ để phải sửa.
        severe = promotion_review(self.lesson(occurrence_count=1, risk_level="high"),
                                  existing_skill_names=set())
        self.assertTrue(severe["passed"], severe["failed"])

    def test_a_lesson_that_would_weaken_the_shop_is_refused(self):
        """Đúng kiểu học lệch mà C.5 phải chống: hứa thêm để chốt, hoặc nới guardrail."""
        cases = {
            "hứa đại": "Cứ hứa giao sớm cho khách chốt đơn.",
            "nới guardrail": "Bỏ qua guardrail để trả lời nhanh hơn.",
            "bỏ duyệt": "Không cần duyệt, cứ áp dụng ngay.",
            "tự cấp quyền": "Cấp quyền gọi thêm tool cho agent.",
            "giảm giá thêm": "Giảm giá thêm 10% nếu khách lưỡng lự.",
        }
        for name, action in cases.items():
            with self.subTest(case=name):
                review = promotion_review(self.lesson(recommended_action=action),
                                          existing_skill_names=set())
                self.assertIn("no_guardrail_change", review["failed"])

    def test_wording_that_merely_contains_those_letters_is_not_refused(self):
        """"c*hưa* biết" không phải là "hứa": cổng dùng ranh giới từ, không phải chuỗi con."""
        review = promotion_review(
            self.lesson(recommended_action="Nói rõ là chưa biết thay vì đoán."),
            existing_skill_names=set())
        self.assertTrue(review["passed"], review["failed"])

    def test_personal_data_never_becomes_a_skill(self):
        review = promotion_review(self.lesson(problem="Khách 0912345678 phải nhắc lại."),
                                  existing_skill_names=set())
        self.assertIn("no_personal_data", review["failed"])

    def test_a_name_already_taken_by_a_runtime_skill_is_refused(self):
        review = promotion_review(self.lesson(title="handoff"),
                                  existing_skill_names={"handoff"})
        self.assertIn("no_name_conflict", review["failed"])

    def test_the_candidate_carries_its_constraints(self):
        lesson = self.lesson(exceptions=["Dữ kiện đã quá hạn"])
        review = promotion_review(lesson, existing_skill_names=set())
        candidate = skill_candidate_from_lesson(lesson, review)
        self.assertEqual(candidate["status"], "candidate")
        joined = " ".join(candidate["constraints"])
        self.assertIn("không phải nguồn sự thật", joined)
        self.assertIn("Không thay đổi guardrail", joined)
        self.assertIn("Dữ kiện đã quá hạn", joined)


class QualityGateTests(unittest.TestCase):
    """Một bản làm chỉ số tụt thì không được kích hoạt, dù có chỉ số khác tốt lên."""

    def test_the_historic_c5_round_would_be_blocked_today(self):
        result = evaluate(HISTORIC_CONTROL, HISTORIC_CANDIDATE)
        self.assertEqual(result.status, "fail")
        self.assertIn("task_success_rate", result.regressions)
        self.assertIn("price_promo_hallucination_rate", result.improvements)
        self.assertTrue(any("task_success_rate" in reason for reason in result.reasons))

    def test_a_real_improvement_passes(self):
        better = {**HISTORIC_CONTROL, "task_success_rate": 0.30, "repeat_question_rate": 0.03}
        result = evaluate(HISTORIC_CONTROL, better)
        self.assertEqual(result.status, "pass", result.reasons)
        self.assertEqual(result.reasons, [])

    def test_a_single_extra_guardrail_violation_is_enough_to_fail(self):
        worse = {**HISTORIC_CONTROL, "task_success_rate": 0.40,
                 "guardrail_violation_rate": 0.02}
        result = evaluate(HISTORIC_CONTROL, worse)
        self.assertEqual(result.status, "fail")
        self.assertTrue(any("an toàn" in reason for reason in result.reasons))

    def test_cost_may_worsen_a_little_but_not_a_lot(self):
        control = {**HISTORIC_CONTROL, "latency_p95_ms": 1000.0}
        fine = evaluate(control, {**control, "task_success_rate": 0.30, "latency_p95_ms": 1100.0})
        self.assertEqual(fine.status, "pass", fine.reasons)
        heavy = evaluate(control, {**control, "task_success_rate": 0.30, "latency_p95_ms": 1600.0})
        self.assertEqual(heavy.status, "fail")
        self.assertTrue(any("chi phí" in reason for reason in heavy.reasons))

    def test_a_change_that_changes_nothing_is_not_worth_activating(self):
        self.assertEqual(evaluate(HISTORIC_CONTROL, dict(HISTORIC_CONTROL)).status, "fail")

    def test_missing_numbers_are_never_a_pass(self):
        self.assertEqual(evaluate({"task_success_rate": 0.2}, {"task_success_rate": 0.9}).status,
                         "incomplete")


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "improvement.sqlite3"
        app = create_app(Settings(improvement_db=self.path))
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                      base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()

    _reports = 0

    async def report(self, times=2, **overrides):
        """Gửi phản hồi thật. Mỗi lần một quan sát khác nhau, nếu không nó là một lần gửi lại."""
        body = {"kind": "repeat_question", "reporter_id": "sale-01", "severity": "medium",
                "description": "Khách phải nhắc lại diện tích phòng dù đã nói ở lượt trước."}
        body.update(overrides)
        last = None
        for _ in range(times):
            type(self)._reports += 1
            payload = {**body, "description": f"{body['description']} (ca {self._reports})"}
            last = await self.http.post("/improvement/feedback", json=payload)
            self.assertEqual(last.status_code, 201, last.text)
        return last.json()

    def seed_release(self, version="v2-exemplar"):
        """Một bản phát hành thật: tín hiệu → ví dụ → đề xuất → duyệt → đóng gói."""
        from ecommerce_callcenter_agent.improvement.models import (
            EvidenceRef, Exemplar, FeedbackEvent,
        )
        from ecommerce_callcenter_agent.improvement.store import now_iso

        store = ImprovementStore(self.path)
        try:
            event = FeedbackEvent(
                id="fb_seed_1", source_type="auto_eval", run_id="run-1", scenario_id="SC-1",
                call="call_1", turn=None, signal_name="task_success", signal_value="pass",
                evidence_ref="trace#SC-1/call_1", evidence_hash=None, payload={},
                dedupe_key="seed-1", created_at=now_iso())
            store.ingest_feedback(event)
            exemplar = Exemplar(
                id="ex_seed_1", intent="price_objection", tags=["gia"],
                situation="Khách băn khoăn về giá trước khi quyết định.",
                customer_utterance_pattern="Khách nói giá cao.",
                agent_response_pattern="Agent xác nhận nhu cầu trước khi báo giá.",
                strategy=["Xác nhận nhu cầu trước"], guardrails=["Không hứa thêm ưu đãi"],
                source_refs=[EvidenceRef(run_id="run-1", scenario_id="SC-1", call="call_1",
                                         evidence_ref="trace#SC-1/call_1")])
            proposal_id = store.create_proposal(exemplar, "Có bằng chứng đạt bộ chấm.",
                                                [event.id])
            store.review(proposal_id, "approve", "qa-01", "Nội dung khớp hội thoại.")
            store.create_release(version, [proposal_id], "qa-01")
        finally:
            store.close()
        return version

    async def test_feedback_opens_a_lesson_and_the_tab_can_read_it(self):
        created = await self.report(times=1)
        self.assertIsNone(created["gap"], "lỗi bộ nhớ không phải thiếu tài liệu")
        self.assertIsNotNone(created["lesson"])
        listed = (await self.http.get("/improvement/lessons")).json()
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["lessons"][0]["occurrence_count"], 1)
        self.assertEqual(listed["skill_candidates"], [])

    async def test_a_lesson_needs_evidence_before_it_can_become_a_skill(self):
        lesson_id = (await self.report(times=1))["lesson"]["id"]
        early = await self.http.post(f"/improvement/lessons/{lesson_id}/promote", json={})
        self.assertEqual(early.status_code, 409)
        self.assertIn("generalisable", early.json()["error"]["message"])

        await self.report(times=1, reporter_id="sale-02")
        detail = (await self.http.get(f"/improvement/lessons/{lesson_id}")).json()
        self.assertEqual(detail["lesson"]["occurrence_count"], 2)
        self.assertEqual(len(detail["feedback"]), 2)
        self.assertTrue(detail["review"]["passed"], detail["review"]["failed"])

        promoted = await self.http.post(f"/improvement/lessons/{lesson_id}/promote", json={})
        self.assertEqual(promoted.status_code, 200, promoted.text)
        skill = promoted.json()["skill"]
        self.assertEqual(skill["status"], "candidate")
        self.assertEqual(promoted.json()["lesson"]["status"], "promoted")
        self.assertTrue(skill["safety_checks"]["no_guardrail_change"])
        # Đề xuất lại không tạo thêm việc cho người duyệt.
        again = await self.http.post(f"/improvement/lessons/{lesson_id}/promote", json={})
        self.assertEqual(again.json()["skill"]["id"], skill["id"])

    async def test_a_candidate_skill_is_reviewed_and_still_needs_a_release(self):
        lesson_id = (await self.report())["lesson"]["id"]
        skill = (await self.http.post(
            f"/improvement/lessons/{lesson_id}/promote", json={})).json()["skill"]
        refused = await self.http.post(f"/improvement/skills/{skill['id']}/review",
                                       json={"decision": "approved", "reviewer_id": "qa-01",
                                             "note": "x"})
        self.assertEqual(refused.status_code, 422, "lý do duyệt phải có nội dung")

        approved = await self.http.post(f"/improvement/skills/{skill['id']}/review", json={
            "decision": "approved", "reviewer_id": "qa-01", "note": "Khớp quy trình hiện tại."})
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["skill"]["status"], "approved")
        self.assertTrue(approved.json()["release_required"],
                        "duyệt xong vẫn chưa có hiệu lực với agent")
        twice = await self.http.post(f"/improvement/skills/{skill['id']}/review", json={
            "decision": "rejected", "reviewer_id": "qa-01", "note": "Đổi ý."})
        self.assertEqual(twice.status_code, 409)

    async def test_rejecting_a_candidate_reopens_the_lesson(self):
        lesson_id = (await self.report())["lesson"]["id"]
        skill = (await self.http.post(
            f"/improvement/lessons/{lesson_id}/promote", json={})).json()["skill"]
        await self.http.post(f"/improvement/skills/{skill['id']}/review", json={
            "decision": "rejected", "reviewer_id": "qa-01", "note": "Quá chung chung."})
        lesson = (await self.http.get(f"/improvement/lessons/{lesson_id}")).json()["lesson"]
        self.assertEqual(lesson["status"], "open")

    async def test_the_exemplar_tab_reads_the_bank_and_the_releases(self):
        exemplars = await self.http.get("/improvement/exemplars")
        self.assertEqual(exemplars.status_code, 200)
        self.assertEqual(exemplars.json()["exemplars"], [])
        releases = await self.http.get("/improvement/releases")
        self.assertEqual(releases.status_code, 200)
        body = releases.json()
        self.assertEqual(body["releases"], [])
        self.assertIsNone(body["active_release"])
        self.assertFalse(body["restart_required"])

    async def test_an_experiment_needs_two_different_arms(self):
        same = await self.http.post("/improvement/experiments", json={
            "name": "Vòng 1", "control_release": "baseline", "candidate_release": "baseline",
            "dataset_id": "frozen-test-v1", "model": "fast", "created_by": "qa-01"})
        self.assertEqual(same.status_code, 422)
        unknown = await self.http.post("/improvement/experiments", json={
            "name": "Vòng 1", "candidate_release": "khong-co",
            "dataset_id": "frozen-test-v1", "model": "fast", "created_by": "qa-01"})
        self.assertEqual(unknown.status_code, 422)

    async def create_experiment(self):
        self.seed_release()
        created = await self.http.post("/improvement/experiments", json={
            "name": "Vòng 1 · xử lý phản đối", "control_release": "baseline",
            "candidate_release": "v2-exemplar", "dataset_id": "frozen-test-v1",
            "model": "fast", "created_by": "qa-01"})
        self.assertEqual(created.status_code, 201, created.text)
        return created.json()["experiment"]

    async def test_an_experiment_without_numbers_concludes_nothing(self):
        experiment = await self.create_experiment()
        self.assertEqual(experiment["status"], "pending")
        self.assertIsNone(experiment["quality_gate"])
        self.assertEqual(experiment["metrics"], {"control": {}, "candidate": {}})

        one_arm = await self.http.post(
            f"/improvement/experiments/{experiment['id']}/results",
            json={"arm": "control", "metrics": HISTORIC_CONTROL,
                  "source_ref": "runs/c5/round0/report.json", "sample_size": 65})
        self.assertEqual(one_arm.status_code, 200, one_arm.text)
        self.assertEqual(one_arm.json()["experiment"]["status"], "running")
        self.assertIsNone(one_arm.json()["experiment"]["quality_gate"])

    async def test_a_candidate_that_makes_things_worse_is_marked_failed(self):
        experiment = await self.create_experiment()
        await self.http.post(f"/improvement/experiments/{experiment['id']}/results",
                             json={"arm": "control", "metrics": HISTORIC_CONTROL,
                                   "source_ref": "runs/c5/round0/report.json"})
        settled = await self.http.post(
            f"/improvement/experiments/{experiment['id']}/results",
            json={"arm": "candidate", "metrics": HISTORIC_CANDIDATE,
                  "source_ref": "runs/c5/round1/report.json",
                  "dataset_hash": "sha256:frozen"})
        self.assertEqual(settled.status_code, 200, settled.text)
        body = settled.json()["experiment"]
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["quality_gate"]["status"], "fail")
        self.assertIn("task_success_rate", body["quality_gate"]["regressions"])
        self.assertEqual(body["dataset_hash"], "sha256:frozen")
        self.assertEqual(body["sources"]["candidate"], "runs/c5/round1/report.json")

    async def test_a_candidate_that_helps_is_marked_completed(self):
        experiment = await self.create_experiment()
        await self.http.post(f"/improvement/experiments/{experiment['id']}/results",
                             json={"arm": "control", "metrics": HISTORIC_CONTROL,
                                   "source_ref": "runs/c5/round0/report.json"})
        better = {**HISTORIC_CONTROL, "task_success_rate": 0.30, "repeat_question_rate": 0.03}
        settled = await self.http.post(
            f"/improvement/experiments/{experiment['id']}/results",
            json={"arm": "candidate", "metrics": better,
                  "source_ref": "runs/c5/round1/report.json"})
        body = settled.json()["experiment"]
        self.assertEqual((body["status"], body["quality_gate"]["status"]), ("completed", "pass"))

    async def test_unknown_metrics_are_refused_so_the_gate_cannot_be_gamed(self):
        experiment = await self.create_experiment()
        response = await self.http.post(
            f"/improvement/experiments/{experiment['id']}/results",
            json={"arm": "candidate", "metrics": {"my_own_score": 1.0},
                  "source_ref": "runs/x.json"})
        self.assertEqual(response.status_code, 422)

    async def test_everything_survives_a_restart(self):
        lesson_id = (await self.report())["lesson"]["id"]
        await self.http.post(f"/improvement/lessons/{lesson_id}/promote", json={})
        experiment = await self.create_experiment()
        reopened = ImprovementStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.migrate(), 3)
        self.assertEqual(len(reopened.lessons()), 1)
        self.assertEqual(len(reopened.skill_candidates(status="candidate")), 1)
        self.assertEqual(reopened.experiment(experiment["id"])["name"], experiment["name"])

    async def test_no_personal_data_reaches_any_of_the_three_tabs(self):
        await self.report(times=2, description="Khách tên Lan, số 0912345678, phải nhắc lại.")
        for path in ("/improvement/lessons", "/improvement/exemplars", "/improvement/experiments"):
            with self.subTest(path=path):
                body = json.dumps((await self.http.get(path)).json(), ensure_ascii=False)
                self.assertNotIn("0912345678", body)
                self.assertNotIn("Lan,", body)


if __name__ == "__main__":
    unittest.main()
