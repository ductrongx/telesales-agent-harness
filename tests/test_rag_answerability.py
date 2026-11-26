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
    def test_unseen_compatibility_paraphrase_needs_explicit_relation(self):
        self.assertEqual(evidence_sufficiency(
            "Mẫu ghế này có gắn vừa chiếc Toyota Vios không?",
            result("Chicco nhóm 0+/1, lắp ISOFIX hoặc dây an toàn. Không có thông tin về khả năng tương thích với từng dòng xe cụ thể.")),
            (False, "explicit_relation_gap"))

    def test_missing_product_entity_is_insufficient(self):
        self.assertEqual(evidence_sufficiency(
            "Cửa hàng có màng lọc Sharp không?", result("Màng lọc AirPure và Xiaomi đang được bán.")),
            (False, "missing_entity"))

    def test_supported_product_query_passes(self):
        self.assertEqual(evidence_sufficiency(
            "Kangaroo có mấy lõi lọc?", result("Máy Kangaroo có 10 lõi lọc.")),
            (True, "sufficient"))

    def test_multi_chunk_evidence_is_considered_together(self):
        self.assertEqual(evidence_sufficiency(
            "AirPure X dùng màng lọc nào?", result("Máy AirPure X.", "SKU-AP-FLT-X dùng cho AirPure X.")),
            (True, "sufficient"))


if __name__ == "__main__":
    unittest.main()
