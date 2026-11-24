"""Canonical entity boundaries and BTC-compatible aggregate invariants."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import unittest

GEN_DIR = Path(__file__).resolve().parents[1] / "dataset" / "genaration"
sys.path.insert(0, str(GEN_DIR))
from entity_contract import ENTITY_TYPES, aggregate_entities, validate_entities
from schemas import GroundTruthDialogue, GroundTruthDocument, Turn


class EntityContractTests(unittest.TestCase):

    def test_entity_keys_match_btc_source_and_all_dialogues_validate(self):
        document = json.loads((GEN_DIR.parent / "btc/asr/ground_truth.json").read_text(encoding="utf-8"))
        btc_keys = set()
        for dialogue in document["dialogues"]:
            btc_keys.update(dialogue.get("entities", {}))
            for turn in dialogue["turns"]:
                btc_keys.update(turn.get("entities", {}))
                validate_entities(turn.get("entities", {}))
            GroundTruthDialogue.model_validate(dialogue)
        GroundTruthDocument.model_validate(document)
        self.assertEqual(set(ENTITY_TYPES), btc_keys)

    def test_speculative_entity_names_are_rejected(self):
        for key in ("shipping_fee_vnd", "shipping_threshold_vnd", "payment_threshold_vnd",
                    "promo_gift", "quantity", "promo_condition"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_entities({key: 1})
    def test_typed_fields_reject_prose_coercion_and_nested_product_objects(self):
        invalid = [
            {"blocker": "Để chị hỏi chồng rồi quyết định"},
            {"blocker": "doi size"},
            {"blocker": ["can hoi chong", "doi size"]},
            {"payment": "thanh toán khi nhận hàng"},
            {"price_vnd": "5200000"},
            {"price_vnd": True},
            {"price_vnd": {"SKU-AP-Y": 5200000}},
            {"in_stock": "question"},
            {"room_area_m2": "không quá 15"},
            {"room_area_m2": float("inf")},
            {"room_area_m2": -1},
            {"size_new": "khách muốn đổi lên cỡ lớn hơn"},
            {"promo_expiry": "2026-02-30"},
            {"price_vnd": []},
            {"price_vnd": [5200000, "4890000"]},
            {"price_vnd": [5200000, 5200000]},
            {"promo_gift": "GIFT-FILTER-AP"},
            {"promo_gift_quantity": "một"},
            {"undefined_entity": 1},
        ]
        for entities in invalid:
            with self.subTest(entities=entities), self.assertRaises(ValueError):
                validate_entities(entities)

    def test_zero_fee_and_identifier_leading_zero_remain_meaningful(self):
        entities = {"exchange_fee_vnd": 0, "phone": "0917223456", "payment": "COD"}
        self.assertEqual(validate_entities(entities), entities)

    def test_blocker_on_customer_opening_is_valid_but_agent_recap_is_not(self):
        customer = Turn.model_validate({
            "idx": 1, "speaker": "C", "text": "Chị chưa chốt được, phải hỏi chồng đã.",
            "entities": {"blocker": "can hoi chong"},
        })
        with self.assertRaises(ValueError):
            Turn.model_validate({
                "idx": 2, "speaker": "A", "text": "Dạ, chị cứ hỏi anh nhà nhé.",
                "entities": customer.entities,
            })

    def test_aggregate_keeps_all_distinct_mentions_in_order_not_last_state(self):
        turns = [
            {"entities": {"sku": ["SKU-AP-Y", "SKU-AP-X"], "price_vnd": [5200000, 4890000], "in_stock": False}},
            {"entities": {"sku": "SKU-AP-Y", "price_vnd": 5200000, "in_stock": True}},
            {"entities": {"blocker": "can hoi chong"}},
        ]
        entities, multi = aggregate_entities(turns)
        self.assertEqual(entities, {
            "sku": ["SKU-AP-Y", "SKU-AP-X"], "price_vnd": [5200000, 4890000],
            "in_stock": [False, True], "blocker": "can hoi chong",
        })
        # Values keep their order of mention; the names of the multi-valued fields are sorted,
        # as the organisers list them.
        self.assertEqual(multi, ["in_stock", "price_vnd", "sku"])

    def test_aggregate_cannot_add_unspoken_values_or_reorder_mentions(self):
        document = json.loads((GEN_DIR.parent / "btc/asr/ground_truth.json").read_text(encoding="utf-8"))
        original = document["dialogues"][0]
        variants = []
        extra = copy.deepcopy(original)
        extra["entities"]["in_stock"] = True
        variants.append(extra)
        reversed_prices = copy.deepcopy(original)
        reversed_prices["entities"]["price_vnd"].reverse()
        variants.append(reversed_prices)
        missing_multi = copy.deepcopy(original)
        missing_multi["entities_multi"] = ["sku"]
        variants.append(missing_multi)
        for dialogue in variants:
            with self.subTest(entities=dialogue["entities"]), self.assertRaises(ValueError):
                GroundTruthDialogue.model_validate(dialogue)


if __name__ == "__main__":
    unittest.main()
