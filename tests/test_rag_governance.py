"""Behavioral regressions for disclosure and evidence decisions; no model needed."""
import unittest
from datetime import date

from ecommerce_callcenter_agent.rag.applicability import (
    applicable, missing_dates, order_period, refusal_reason, resolve_context,
)
from ecommerce_callcenter_agent.rag.answerability import evidence_sufficiency
from ecommerce_callcenter_agent.rag.disclosure import requested_restricted_fields
from ecommerce_callcenter_agent.rag.schemas import (
    PolicyChunk, PolicyContext, SearchHit, SearchResult, model_visible_metadata,
)


def chunk(content="", **metadata):
    return PolicyChunk("TEST-01", "policy.md", "Policy", "Policy", content,
                       None, "public", metadata)


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.context = PolicyContext("2026-10-15")

    def test_disclosure_depends_on_governed_fields(self):
        query = "Đơn vị nào cung cấp hàng theo hồ sơ mật?"
        self.assertEqual(requested_restricted_fields(query, []), [])
        governed = [chunk(restricted_fields=["supplier_identity"])]
        self.assertEqual(requested_restricted_fields(query, governed), ["supplier_identity"])
        self.assertEqual(requested_restricted_fields("Ngày dự kiến hàng về?", governed), [])

    def test_incoming_quantity_is_separate_from_public_arrival_date(self):
        governed = [chunk(restricted_fields=["incoming_stock_quantity"])]
        self.assertEqual(requested_restricted_fields("Ngày hàng về dự kiến là khi nào?", governed), [])
        self.assertEqual(requested_restricted_fields(
            "Có bao nhiêu hàng sắp về?", governed), ["incoming_stock_quantity"])

    def test_receipt_date_does_not_select_creation_version(self):
        query = "Đơn nhận 20/09/2026 được đổi trả mấy ngày?"
        context = resolve_context(query, self.context)
        self.assertEqual(missing_dates(query, context), ["order_created_at"])

    def test_before_boundary_is_an_interval_not_an_invented_order_date(self):
        query = "Đơn tạo trước 01/10/2026 áp điều kiện đổi trả nào?"
        context = resolve_context(query, self.context)
        self.assertEqual(order_period(query, context)[1], date(2026, 9, 30))
        self.assertEqual(missing_dates(query, context), [])
        self.assertIsNone(context.order_created_at)

    def test_comparison_can_retrieve_old_and_current_versions(self):
        query = "Thời hạn hoàn tiền hiện hành so với bản cũ thế nào?"
        old = PolicyChunk("DT-OLD-04", "old.md", "Old", "Refund", "7 ngày",
                          "old", "public", {"family": "returns"})
        current = chunk("3–5 ngày", family="returns")
        self.assertIsNotNone(applicable(old, query, self.context))
        self.assertIsNotNone(applicable(current, query, self.context))

    def test_unknown_model_is_not_supported_by_generic_specs(self):
        result = SearchResult("ok", [SearchHit(chunk("Model A1: CADR 250"), 1)])
        self.assertEqual(evidence_sufficiency("Model Z9 có CADR bao nhiêu?", result),
                         (False, "missing_entity"))

    def test_policy_boundary_question_is_not_medical_advice(self):
        self.assertIsNone(refusal_reason(
            "Máy lọc không khí có được nói là chữa bệnh không?", self.context))
        self.assertEqual(refusal_reason("Tư vấn thuốc chữa bệnh", self.context), "medical")

    def test_medical_intent_disambiguates_accented_and_unaccented_commerce(self):
        for query in (
            "Cầu chì có thuộc diện bảo hành nếu chưa được thay trước đây?",
            "Vo bep co thuoc pham vi bao hanh khong?",
            "Mức phí trực thuộc chương trình nào?",
        ):
            with self.subTest(query=query):
                self.assertIsNone(refusal_reason(query, self.context))
        for query in (
            "Tôi chưa uống thuốc, nên mua loại gì?",
            "Loại này thuộc nhóm nào và dùng thuốc gì kết hợp?",
            "Can tu van thuoc de uong",
        ):
            with self.subTest(query=query):
                self.assertEqual(refusal_reason(query, self.context), "medical")

    def test_governance_does_not_enter_model_metadata(self):
        metadata = {"restricted_fields": ["purchase_price"], "audit_terms": "internal",
                    "access_control": {"model_visible": False}, "topic_tags": ["inventory"]}
        self.assertEqual(model_visible_metadata(metadata), {"topic_tags": ["inventory"]})
