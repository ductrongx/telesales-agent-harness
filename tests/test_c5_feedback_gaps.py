"""C.5 · dòng phản hồi của người vận hành và vòng Knowledge Gap.

Đề bài C.5 yêu cầu thu ít nhất hai nguồn feedback và hiện thực ít nhất một cơ chế cải tiến,
trong đó Knowledge Gap Loop là: "câu hỏi agent không trả lời được sẽ tự động ghi lại thành
danh sách thiếu sót → bổ sung vào tài liệu → tự động thêm vào bộ test để lần sau không tái
phạm". Các ca dưới đây kiểm đúng ba mệnh đề đó, cộng với hai điều kiện mà bất cứ dữ liệu
học nào cũng phải thỏa: không giữ PII, và không tự biến mọi lỗi thành một tài liệu mới.
"""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

import httpx

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.improvement.feedback import (
    build_operator_feedback, mask_for_improvement, record_operator_signal,
)
from ecommerce_callcenter_agent.improvement.gaps import (
    category_of, gap_from_feedback, question_key, root_cause_of,
)
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


class MaskingTests(unittest.TestCase):
    """Biên PII của kho cải tiến che mạnh hơn màn hội thoại, và che một chiều."""

    def test_numbers_names_and_addresses_never_reach_the_store(self):
        masked = mask_for_improvement(
            "Agent không trả lời được, khách tên Nguyễn Thị Lan số 0901234567, "
            "CCCD 001234567890, địa chỉ: 12 Lê Lợi phường 5.")
        for secret in ("Nguyễn Thị Lan", "0901234567", "001234567890", "Lê Lợi"):
            self.assertNotIn(secret, masked)
        self.assertIn("[đã ẩn]", masked)

    def test_business_wording_survives_the_mask(self):
        masked = mask_for_improvement(
            "KH tên Lan muốn đổi size nhưng agent nói sai chính sách đổi trả 14 ngày.")
        self.assertNotIn("Lan", masked)
        for kept in ("muốn đổi size", "chính sách đổi trả 14 ngày"):
            self.assertIn(kept, masked)

    def test_internal_token_syntax_is_refused_as_literal_text(self):
        self.assertNotIn("[[", mask_for_improvement("Số của khách là [[PHONE_1]]"))
        # build_operator_feedback che trước khi tạo object, nên muốn kiểm lớp chặn cuối
        # thì phải dựng model trực tiếp: đó là lưới an toàn cho mọi caller tương lai.
        from ecommerce_callcenter_agent.improvement.models import OperatorFeedback

        with self.assertRaises(ValueError):
            OperatorFeedback(id="x", source_type="staff", kind="knowledge_gap",
                             description="số [[PHONE_1]] chưa che", reporter_id="sale-01",
                             evidence_ref="operator_report", dedupe_key="k",
                             created_at="2026-11-27T00:00:00+00:00",
                             updated_at="2026-11-27T00:00:00+00:00")
        self.assertTrue(build_operator_feedback(
            {"kind": "knowledge_gap", "reporter_id": "sale-01",
             "description": "số [[PHONE_1]] chưa che"}).description.endswith("chưa che"))

    def test_a_report_with_no_personal_data_is_left_alone(self):
        text = "Agent trả lời sai điều kiện bảo hành máy lọc không khí."
        self.assertEqual(mask_for_improvement(text), text)


class GroupingTests(unittest.TestCase):
    """Danh sách thiếu sót chỉ dùng được khi cùng một câu hỏi nằm trên cùng một dòng."""

    def test_two_wordings_of_one_question_share_a_key(self):
        self.assertEqual(question_key("Điều kiện bảo hành sản phẩm là gì?"),
                         question_key("Bảo hành sản phẩm có điều kiện gì không ạ?"))

    def test_a_product_name_in_the_question_does_not_split_the_gap(self):
        """Một thiếu sót về chính sách là thiếu sót của tài liệu, không của từng mặt hàng.

        Lỗi thật phát hiện khi chạy trên máy chủ: hai cách hỏi cùng chuyện bảo hành bị tách
        thành hai dòng việc chỉ vì một câu nêu tên loại sản phẩm.
        """
        self.assertEqual(question_key("Điều kiện bảo hành máy lọc không khí là gì?"),
                         question_key("Bảo hành có điều kiện gì không ạ?"))
        self.assertEqual(question_key("Đơn COD trên 2 triệu xác nhận thế nào?"),
                         question_key("Xác nhận đơn COD trên 2 triệu ra sao?"))

    def test_two_questions_about_one_document_but_different_facts_stay_apart(self):
        self.assertNotEqual(question_key("Điều kiện bảo hành là gì?"),
                            question_key("Thời gian bảo hành bao lâu?"))
        self.assertNotEqual(question_key("Phí giao hàng Bình Thạnh bao nhiêu?"),
                            question_key("Thời gian giao hàng mấy ngày?"))

    def test_different_topics_do_not_collapse(self):
        self.assertNotEqual(question_key("Điều kiện bảo hành là gì?"),
                            question_key("Phí giao hàng Bình Thạnh bao nhiêu?"))

    def test_a_question_without_topic_words_keeps_its_own_key(self):
        self.assertTrue(question_key("Sao vậy ạ?").startswith("raw:"))
        self.assertNotEqual(question_key("Sao vậy ạ?"), question_key("Thế nào ạ?"))

    def test_the_category_follows_the_policy_document_it_belongs_to(self):
        self.assertEqual(category_of("Điều kiện bảo hành là gì?"), "bao_hanh")
        self.assertEqual(category_of("Phí giao hàng đi Bình Thạnh?"), "van_chuyen")
        self.assertEqual(category_of("Đơn COD trên 2 triệu xác nhận thế nào?"), "cod")
        self.assertEqual(category_of("Giờ gọi lại của tổng đài?"), "lich_hen")
        self.assertEqual(category_of("Câu hỏi không thuộc chủ đề nào"), "khac")

    def test_the_root_cause_is_read_from_what_the_reporter_could_observe(self):
        self.assertEqual(root_cause_of("knowledge_gap"), "missing_knowledge")
        # Trả lời sai có thể vì tài liệu sai, vì truy hồi trượt, hay vì suy luận sai: không
        # đoán, để người phân loại.
        self.assertEqual(root_cause_of("wrong_answer"), "unclassified")
        self.assertEqual(root_cause_of("wrong_answer", payload={"root_cause_hint": "outdated_knowledge"}),
                         "outdated_knowledge")
        self.assertEqual(root_cause_of("wrong_answer", payload={"root_cause_hint": "bịa"}),
                         "unclassified")

    def test_a_memory_failure_is_not_a_knowledge_gap(self):
        """Khách phải nhắc lại là lỗi dùng bộ nhớ; thêm tài liệu không sửa được gì."""
        for kind in ("repeat_question", "answer_rating", "handoff_reason"):
            with self.subTest(kind=kind):
                self.assertIsNone(gap_from_feedback(
                    {"kind": kind, "description": "Khách phải nhắc lại diện tích phòng",
                     "severity": "medium"}))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "improvement.sqlite3"
        self.store = ImprovementStore(self.path)
        self.addCleanup(self.store.close)

    def report(self, **overrides):
        payload = {"kind": "knowledge_gap", "source_type": "staff", "reporter_id": "sale-01",
                   "severity": "medium", "question": "Điều kiện bảo hành là gì?",
                   "description": "Agent không trả lời được điều kiện bảo hành."}
        payload.update(overrides)
        return record_operator_signal(self.store, payload)

    def test_an_existing_v1_database_gains_the_new_tables_only(self):
        """Database đã ở v1 không bị dựng lại: chỉ migration còn thiếu được chạy."""
        fresh = Path(self.temp.name) / "legacy.sqlite3"
        raw = sqlite3.connect(fresh)
        raw.executescript((Path(ImprovementStore.__module__.replace(".", "/")).parent
                           / "migrations" / "001_initial.sql").read_text(encoding="utf-8")
                          if False else "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        raw.execute("INSERT INTO schema_migrations VALUES (1, '2026-01-01T00:00:00+00:00')")
        raw.commit()
        raw.close()
        store = ImprovementStore(fresh)
        self.addCleanup(store.close)
        names = {row[0] for row in store.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("operator_feedback", names)
        self.assertIn("knowledge_gaps", names)
        self.assertEqual({row[0] for row in store.db.execute(
            "SELECT version FROM schema_migrations")}, {1, 2, 3})

    def test_a_report_opens_a_gap_and_links_the_feedback_to_it(self):
        result = self.report()
        self.assertTrue(result["created"])
        self.assertEqual(result["feedback"]["status"], "linked")
        self.assertEqual(result["gap"]["occurrence_count"], 1)
        self.assertEqual(result["gap"]["category"], "bao_hanh")
        self.assertEqual(result["gap"]["evidence"],
                         [{"source_kind": "operator_feedback",
                           "source_id": result["feedback"]["id"],
                           "noted_at": result["gap"]["evidence"][0]["noted_at"]}])

    def test_the_same_question_from_two_people_is_one_gap_seen_twice(self):
        first = self.report()
        second = self.report(reporter_id="sale-02", question="Bảo hành có điều kiện gì ạ?",
                             description="Khách hỏi bảo hành, agent nói chưa có thông tin.")
        self.assertEqual(first["gap"]["id"], second["gap"]["id"])
        self.assertEqual(second["gap"]["occurrence_count"], 2)
        self.assertEqual(len(second["gap"]["evidence"]), 2)

    def test_resending_one_report_changes_nothing(self):
        first = self.report()
        again = self.report()
        self.assertFalse(again["created"])
        self.assertEqual(again["feedback"]["id"], first["feedback"]["id"])
        self.assertEqual(again["gap"]["occurrence_count"], 1,
                         "bấm gửi lại không phải là một lần gặp mới")
        self.assertEqual(len(self.store.operator_feedback()), 1)

    def test_a_worse_report_raises_the_severity_but_never_lowers_it(self):
        self.report(severity="low")
        raised = self.report(reporter_id="sale-03", severity="high",
                             description="Khách bỏ đơn vì không có thông tin bảo hành.")
        self.assertEqual(raised["gap"]["severity"], "high")
        lowered = self.report(reporter_id="sale-04", severity="low",
                              description="Lại thiếu thông tin bảo hành lần nữa.")
        self.assertEqual(lowered["gap"]["severity"], "high")

    def test_a_resolved_gap_that_comes_back_is_reopened(self):
        opened = self.report()
        self.store.resolve_gap(opened["gap"]["id"], status="resolved", resolved_by="qa-01",
                               note="Đã bổ sung mục bảo hành.",
                               policy_source_refs=["dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01"],
                               regression_case={"case_id": "reg_1"})
        self.assertEqual(self.store.gap(opened["gap"]["id"])["status"], "resolved")
        again = self.report(reporter_id="sale-09", description="Vẫn chưa trả lời được bảo hành.")
        self.assertEqual(again["gap"]["status"], "open",
                         "bằng chứng mới nói rằng nó chưa thật sự được giải quyết")

    def test_a_resolved_gap_needs_an_official_source(self):
        opened = self.report()
        with self.assertRaises(ValueError):
            self.store.resolve_gap(opened["gap"]["id"], status="resolved", resolved_by="qa-01",
                                   note="Đã sửa", policy_source_refs=[], regression_case=None)

    def test_everything_survives_a_restart(self):
        self.report()
        self.store.close()
        reopened = ImprovementStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(len(reopened.operator_feedback()), 1)
        self.assertEqual(len(reopened.gaps()), 1)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    """Giao diện chỉ được phép dùng những gì các endpoint này thực sự trả về."""

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "improvement.sqlite3"
        from ecommerce_callcenter_agent.rag.ingestion import DEFAULT_CORPUS, ingest_policy

        index = Path(self.temp.name) / "policy-index.json"
        ingest_policy(DEFAULT_CORPUS, index)
        app = create_app(Settings(improvement_db=self.path, rag_index=index))
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                      base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()

    async def post(self, **overrides):
        body = {"kind": "knowledge_gap", "reporter_id": "sale-01",
                "question": "Điều kiện bảo hành là gì?",
                "description": "Agent không trả lời được, khách tên Lan số 0901234567."}
        body.update(overrides)
        return await self.http.post("/improvement/feedback", json=body)

    async def get_json(self, path):
        response = await self.http.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_a_staff_report_is_stored_masked_and_opens_a_gap(self):
        created = await self.post()
        self.assertEqual(created.status_code, 201, created.text)
        body = created.json()
        self.assertTrue(body["created"])
        self.assertNotIn("0901234567", json.dumps(body, ensure_ascii=False))
        self.assertNotIn("Lan", body["feedback"]["description"])
        self.assertEqual(body["gap"]["root_cause"], "missing_knowledge")

        listed = await self.get_json("/improvement/feedback")
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["feedback"][0]["source_type"], "staff")
        self.assertIn("evaluation_signals", listed,
                      "giao diện phải thấy C.5 đang chạy trên hai dòng tín hiệu")

        gaps = await self.get_json("/improvement/gaps")
        self.assertEqual(gaps["total"], 1)
        detail = await self.get_json(f"/improvement/gaps/{gaps['gaps'][0]['id']}")
        self.assertEqual(len(detail["feedback"]), 1)
        self.assertNotIn("0901234567", json.dumps(detail, ensure_ascii=False))

    async def test_a_thumbs_down_on_a_suggestion_is_feedback_not_a_gap(self):
        response = await self.post(kind="answer_rating", rating="down",
                                   conversation_id="conv-1", question=None,
                                   description="Gợi ý này không phù hợp tình huống.")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertIsNone(response.json()["gap"])
        self.assertEqual((await self.get_json("/improvement/gaps"))["total"], 0)
        rated = await self.get_json("/improvement/feedback?kind=answer_rating")
        self.assertEqual(rated["total"], 1)
        self.assertEqual(rated["feedback"][0]["rating"], "down")

    async def test_a_rating_without_a_target_is_refused(self):
        for body in ({"kind": "answer_rating", "reporter_id": "s", "description": "xxx"},
                     {"kind": "answer_rating", "rating": "up", "reporter_id": "s",
                      "description": "xxx"}):
            with self.subTest(body=body):
                response = await self.http.post("/improvement/feedback", json=body)
                self.assertEqual(response.status_code, 422)

    async def test_filters_and_paging_work_on_real_rows(self):
        await self.post()
        await self.post(kind="repeat_question", question=None,
                        description="Khách phải nhắc lại diện tích phòng.")
        await self.post(kind="answer_rating", rating="up", conversation_id="conv-2",
                        question=None, description="Gợi ý đúng, đã chốt đơn.")
        self.assertEqual((await self.get_json("/improvement/feedback"))["total"], 3)
        self.assertEqual(
            (await self.get_json("/improvement/feedback?kind=repeat_question"))["total"], 1)
        page = await self.get_json("/improvement/feedback?limit=2&offset=0")
        self.assertEqual((len(page["feedback"]), page["total"]), (2, 3))
        rest = await self.get_json("/improvement/feedback?limit=2&offset=2")
        self.assertEqual(len(rest["feedback"]), 1)
        pending = await self.get_json("/improvement/feedback?status=pending")
        self.assertEqual(pending["total"], 1,
                         "phản hồi mở ra gap hoặc bài học thì chuyển linked; 👍 không mở ra gì")

    async def test_marking_a_feedback_processed(self):
        created = await self.post(kind="repeat_question", question=None,
                                  description="Khách nhắc lại hai lần.")
        feedback_id = created.json()["feedback"]["id"]
        done = await self.http.post(f"/improvement/feedback/{feedback_id}/status",
                                    json={"status": "dismissed"})
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.json()["feedback"]["status"], "dismissed")
        missing = await self.http.post("/improvement/feedback/khong-co/status",
                                       json={"status": "triaged"})
        self.assertEqual(missing.status_code, 404)

    async def test_resolving_a_gap_writes_the_source_and_the_regression_case(self):
        gap_id = (await self.post(
            question="Điều kiện bảo hành máy lọc không khí là gì?")).json()["gap"]["id"]
        refused = await self.http.post(f"/improvement/gaps/{gap_id}/resolve", json={
            "status": "resolved", "resolved_by": "qa-01", "note": "Đã bổ sung tài liệu."})
        self.assertEqual(refused.status_code, 422, "khép gap mà không có nguồn thì không được")
        unknown = await self.http.post(f"/improvement/gaps/{gap_id}/resolve", json={
            "status": "resolved", "resolved_by": "qa-01", "note": "Kiểm tra nguồn.",
            "policy_source_refs": ["tai-lieu-chua-lap-chi-muc.md"]})
        self.assertEqual(unknown.json()["error"]["code"], "policy_not_indexed")

        ok = await self.http.post(f"/improvement/gaps/{gap_id}/resolve", json={
            "status": "resolved", "resolved_by": "qa-01", "note": "Đã bổ sung mục BH-01.",
            "policy_source_refs": ["dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01"]})
        self.assertEqual(ok.status_code, 200, ok.text)
        gap = ok.json()["gap"]
        self.assertEqual(gap["status"], "resolved")
        self.assertEqual(gap["resolved_by"], "qa-01")
        case = gap["regression_case"]
        self.assertEqual(case["suite"], "knowledge_regression")
        self.assertEqual(case["gap_id"], gap_id)
        self.assertEqual(case["expect"]["policy_source_refs"],
                         ["dataset/btc/policy/chinh-sach-bao-hanh.md#BH-01"])
        self.assertTrue(case["expect"]["no_fabricated_policy"])
        self.assertEqual((await self.get_json("/improvement/gaps?status=open"))["total"], 0)
        self.assertEqual((await self.get_json("/improvement/gaps?status=resolved"))["total"], 1)

    async def test_dismissing_a_gap_needs_no_source_but_is_recorded(self):
        gap_id = (await self.post()).json()["gap"]["id"]
        response = await self.http.post(f"/improvement/gaps/{gap_id}/resolve", json={
            "status": "dismissed", "resolved_by": "qa-02",
            "note": "Câu hỏi ngoài phạm vi kinh doanh."})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["gap"]["status"], "dismissed")
        self.assertIsNone(response.json()["gap"]["regression_case"])

    async def test_unknown_ids_are_not_found_not_a_crash(self):
        self.assertEqual((await self.http.get("/improvement/gaps/khong-co")).status_code, 404)
        resolve = await self.http.post("/improvement/gaps/khong-co/resolve", json={
            "status": "dismissed", "resolved_by": "qa", "note": "không tồn tại"})
        self.assertEqual(resolve.status_code, 404)
        # Thân yêu cầu sai thì 422 đến trước, đúng thứ tự: không đi tra một id với dữ liệu
        # chưa hợp lệ.
        invalid = await self.http.post("/improvement/gaps/khong-co/resolve", json={
            "status": "dismissed", "resolved_by": "qa", "note": "x"})
        self.assertEqual(invalid.status_code, 422)

    async def test_the_store_must_be_configured_before_anything_is_accepted(self):
        unconfigured = create_app(Settings())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=unconfigured),
                                     base_url="http://test") as client:
            for path in ("/improvement/feedback", "/improvement/gaps"):
                self.assertEqual((await client.get(path)).status_code, 503)


if __name__ == "__main__":
    unittest.main()
