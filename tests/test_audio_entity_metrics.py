"""Strict entity scoring must expose extras that BTC any-match hides."""
import unittest

from ecommerce_callcenter_agent.evaluation.entity_metrics import score_entities, score_aligned_turn_entities
from ecommerce_callcenter_agent.perception.fallback import fallback_entities
from ecommerce_callcenter_agent.audio.extract import _draft_entities, catalog_candidates


class EntityMetricsTests(unittest.TestCase):
    def test_multi_value_partial_match_and_false_positive_sku(self):
        reference = {"dialogues": [
            {"id": "A", "entities": {"price_vnd": [4890000, 5000000], "sku": "SKU-1"}},
            {"id": "B", "entities": {"budget_vnd": 3000000}},
        ]}
        predictions = {
            "A": {"entities": {"price_vnd": [4890000, 3000], "sku": "SKU-2"}},
            "B": {"entities": {"sku": "SKU-9"}},
        }
        result = score_entities(reference, predictions)
        self.assertEqual(result["micro"]["tp"], 1)
        self.assertEqual(result["micro"]["fp"], 3)
        self.assertEqual(result["micro"]["fn"], 3)
        self.assertEqual(result["per_field"]["price_vnd"]["exact_slots"], 0)
        self.assertEqual(result["per_field"]["price_vnd"]["wrong_slots"], 1)
        self.assertEqual(result["per_field"]["budget_vnd"]["missing_slots"], 1)
        self.assertEqual(result["sku_false_positive_rate_no_sku_dialogues"], 1)

    def test_failed_extraction_is_unmeasured(self):
        reference = {"dialogues": [{"id": "A", "entities": {"sku": "SKU-1"}}]}
        result = score_entities(reference, {"A": {"entities": {}}}, completed_ids=set())
        self.assertEqual(result["status"], "not_measured")
        self.assertIsNone(result["micro"]["recall"])
        self.assertEqual(result["unmeasured_ids"], ["A"])

    def test_explicit_budget_and_free_shipping_threshold(self):
        cases = [
            ("Ngân sách: 5.690.500 đồng", "budget_vnd", 5690500),
            ("Bên em giao miễn phí vì đơn trên 2 triệu đồng", "min_free_ship_vnd", 2000000),
            ("Đơn trên 2 triệu đồng thì giao miễn phí", "min_free_ship_vnd", 2000000),
        ]
        for utterance, name, amount in cases:
            with self.subTest(utterance=utterance):
                found = fallback_entities(utterance, "turn-1", "2026-10-15", recording_context=True)
                self.assertIn((name, amount), {(entity.name, entity.value) for entity in found})
                self.assertTrue(all(entity.source_text in utterance for entity in found))

    def test_no_free_shipping_from_unrelated_minimum(self):
        utterance = "Đơn trên 2 triệu đồng; phí ship 30 nghìn đồng."
        found = fallback_entities(utterance, "turn-1", "2026-10-15", recording_context=True)
        self.assertFalse(any(entity.name == "min_free_ship_vnd" for entity in found))

    def test_per_turn_requires_complete_explicit_alignment(self):
        reference = {"dialogues": [{"id": "A", "turns": [
            {"idx": 1, "entities": {"sku": "SKU-1"}},
            {"idx": 2, "entities": {"price_vnd": 1000000}},
        ]}]}
        hypotheses = {"A": {"turns": [
            {"turn_id": "x", "entities": {"sku": "SKU-1"}},
            {"turn_id": "y", "entities": {"price_vnd": 1000000}},
        ]}}
        incomplete = score_aligned_turn_entities(reference, hypotheses, {"A": {"1": "x"}})
        self.assertEqual(incomplete["status"], "not_measured")
        aligned = score_aligned_turn_entities(reference, hypotheses,
                                              {"A": {"1": "x", "2": "y"}})
        self.assertEqual(aligned["micro"]["tp"], 2)
        self.assertEqual(aligned["n_dialogues_aligned"], 1)

    def test_unique_numeric_variant_links_but_quantity_and_bare_brand_do_not(self):
        cases = [
            ("Tôi muốn đôi RunLite 2", {"SKU-SN-RUN2"}),
            ("Tôi mua RunLite 2 đôi", set()),
            ("Tôi muốn RunLite", set()),
        ]
        for utterance, expected in cases:
            with self.subTest(utterance=utterance):
                drafts = _draft_entities(utterance, "t1", "2026-10-15", True,
                                         catalog_candidates(utterance))
                self.assertEqual({entity.value for entity in drafts if entity.name == "sku"}, expected)
                self.assertTrue(all(entity.source_text in utterance for entity in drafts))


if __name__ == "__main__":
    unittest.main()
