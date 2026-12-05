"""Generalized evidence-sufficiency regressions, including unseen paraphrases."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from ecommerce_callcenter_agent.rag.answerability import evidence_sufficiency
from ecommerce_callcenter_agent.rag.schemas import SearchHit, SearchResult, PolicyChunk


def result(*contents):
    hits = []
    for i, content in enumerate(contents):
        chunk = PolicyChunk(f"T-{i}", "fixture", "Fixture", "Product evidence", content,
                            None, "public", {})
        hits.append(SearchHit(chunk, 1.0))
    return SearchResult("ok", hits)


class EvidenceSufficiencyTests(unittest.TestCase):
    def test_warranty_for_a_different_category_is_not_support(self):
        self.assertEqual(evidence_sufficiency(
            "Laptop mua tại cửa hàng bảo hành bao lâu?",
            result("Máy lọc AirPure bảo hành 24 tháng; xe đẩy bảo hành 12 tháng.")),
            (False, "missing_entity"))
        self.assertEqual(evidence_sufficiency(
            "Xe đẩy mua tại cửa hàng bảo hành bao lâu?",
            result("Xe đẩy bảo hành 12 tháng.")),
            (True, "sufficient"))

    def test_requested_delivery_method_requires_evidence(self):
        self.assertEqual(evidence_sufficiency(
            "Shop có giao hàng bằng tàu ngầm đến đảo không?",
            result("Giao hàng hải đảo trong 5–7 ngày.")),
            (False, "unsupported_attribute"))

    def test_app_does_not_imply_support_for_voice_assistant(self):
        self.assertEqual(evidence_sufficiency(
            "AirPure Y điều khiển bằng Siri được không?",
            result("AirPure Y có app điều khiển và khóa trẻ em.")),
            (False, "unsupported_attribute"))

    def test_finite_service_life_does_not_support_unlimited_use(self):
        self.assertEqual(evidence_sufficiency(
            "Màng lọc có tái sử dụng vô thời hạn không?",
            result("Màng lọc cần thay sau 6–12 tháng.")),
            (False, "unsupported_guarantee"))

    def test_water_filter_category_is_not_an_unknown_brand(self):
        self.assertEqual(evidence_sufficiency(
            "Máy lọc nước Karofi bảo hành mấy năm?",
            result("Máy lọc nước RO Karofi: thân máy bảo hành 36 tháng.")),
            (True, "sufficient"))

    def test_agent_identity_question_is_not_a_product_reference(self):
        self.assertEqual(evidence_sufficiency(
            "Khách hỏi em là người hay máy thì trả lời sao?",
            result("Trung thực giới thiệu là trợ lý ảo, có thể chuyển người thật.")),
            (True, "sufficient"))

    def test_gift_code_does_not_block_general_combo_policy(self):
        self.assertEqual(evidence_sufficiency(
            "Combo AirPure Y có được tặng màng lọc GIFT-FILTER không?",
            result("Combo AirPure Y không áp thêm khuyến mãi của thành phần.")),
            (True, "sufficient"))

    def test_unseen_compatibility_paraphrase_needs_explicit_relation(self):
        self.assertEqual(evidence_sufficiency(
            "Mẫu ghế này có gắn vừa chiếc Toyota Vios không?",
            result("Chicco nhóm 0+/1, lắp ISOFIX hoặc dây an toàn. Không có thông tin về khả năng tương thích với từng dòng xe cụ thể.")),
            (False, "explicit_relation_gap"))

    def test_missing_product_entity_is_insufficient(self):
        self.assertEqual(evidence_sufficiency(
            "Cửa hàng có màng lọc Sharp không?", result("Màng lọc AirPure và Xiaomi đang được bán.")),
            (False, "missing_entity"))
        self.assertEqual(evidence_sufficiency(
            "Bên em có bán màng lọc cho máy Sharp không?",
            result("Màng lọc AirPure và Xiaomi đang được bán.")),
            (False, "missing_entity"))

    def test_supported_product_query_passes(self):
        self.assertEqual(evidence_sufficiency(
            "Kangaroo có mấy lõi lọc?", result("Máy Kangaroo có 10 lõi lọc.")),
            (True, "sufficient"))

    def test_multi_chunk_evidence_is_considered_together(self):
        self.assertEqual(evidence_sufficiency(
            "AirPure X dùng màng lọc nào?", result("Máy AirPure X.", "SKU-AP-FLT-X dùng cho AirPure X.")),
            (True, "sufficient"))

    def test_order_id_in_source_query_is_not_treated_as_a_product_model(self):
        self.assertEqual(evidence_sufficiency(
            "Chị mới nhận đơn mã OD682780 sáng nay.\nĐổi size trong bao nhiêu ngày?",
            result("Sản phẩm được đổi trả trong vòng 7 ngày.")),
            (True, "sufficient"))


if __name__ == "__main__":
    unittest.main()
