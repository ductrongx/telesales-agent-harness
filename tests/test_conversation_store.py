"""Composite scenario identity, atomic JSONL writes, and multi-journey statistics."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

GEN_DIR = Path(__file__).resolve().parents[1] / "dataset/genaration"
sys.path.insert(0, str(GEN_DIR))
from conversation_store import CONVERSATIONS_FILE, read_conversations, write_conversations
from dataset_stats import write_dataset_summary
from seed_data import SeedData


def scenario(customer, journey, session_ids):
    return {
        "customer_id": customer, "journey_id": journey, "name": customer,
        "honorific": "chị", "phone": "0901234567", "fb_id": None, "zalo_id": None,
        "region": "bac", "province_city": None, "district": None, "address_detail": None,
        "shared_phone_with": None, "orders": [],
        "sessions": [
            {"session_id": sid, "journey_id": journey, "session_index": index,
             "channel": "hotline", "call_date": f"2026-10-{index + 15:02d}",
             "scenario_type": "price_comparison", "persona_id": "khach_so_gia",
             "customer_gender": "f", "customer_region": "bac", "agent_gender": "f",
             "agent_region": "nam", "stop_reason": "customer_done",
             "turns": [{"idx": 1, "speaker": "C", "text": "Giá bao nhiêu em?"},
                       {"idx": 2, "speaker": "A", "text": "Giá năm triệu đồng chị ạ."}]}
            for index, sid in enumerate(session_ids, 1)
        ],
    }


class ConversationStoreTests(unittest.TestCase):
    def test_composite_keys_and_histograms_do_not_merge_different_scenarios(self):
        rows = [scenario("C1", "J1", ["S11", "S12"]),
                scenario("C1", "J2", ["S21"]), scenario("C2", "J1", ["S31", "S32"])]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_conversations(root, rows)
            self.assertTrue((root / CONVERSATIONS_FILE).is_file())
            self.assertFalse((root / "conversations.jsonl").exists())
            stored = read_conversations(root)
            self.assertEqual([(row.customer_id, row.journey_id) for row in stored],
                             [("C1", "J1"), ("C1", "J2"), ("C2", "J1")])
            stats = write_dataset_summary(root)
            self.assertEqual((stats["total_customers"], stats["total_journeys"], stats["total_sessions"]), (2, 3, 5))
            self.assertEqual(stats["sessions_per_customer"], {"2": 1, "3": 1})
            self.assertEqual(stats["sessions_per_journey"], {"1": 1, "2": 2})
            self.assertEqual(stats["by_scenario_type"]["price_comparison"]["multi_session_journeys"], 2)

    def test_legacy_root_file_is_not_used_as_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "conversations.jsonl").write_text(
                json.dumps(scenario("C1", "J1", ["S11"])) + "\n", encoding="utf-8")
            self.assertEqual(read_conversations(root), [])

            write_conversations(root, [scenario("C2", "J2", ["S21"])])
            self.assertEqual([row.customer_id for row in read_conversations(root)], ["C2"])
            self.assertTrue((root / "conversations.jsonl").exists())

    def test_invalid_replacements_preserve_existing_file(self):
        original = scenario("C1", "J1", ["S11"])
        invalid_session = scenario("C2", "J2", ["S11"])
        mismatch = copy.deepcopy(original)
        mismatch["sessions"][0]["journey_id"] = "wrong"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_conversations(root, [original])
            before = (root / CONVERSATIONS_FILE).read_bytes()
            for rows in ([original, original], [original, invalid_session], [mismatch]):
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    write_conversations(root, rows)
                self.assertEqual((root / CONVERSATIONS_FILE).read_bytes(), before)

    def test_malformed_later_record_rejects_the_whole_corpus(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / CONVERSATIONS_FILE
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(scenario("C1", "J1", ["S11"])) + "\n{broken\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_conversations(root)

    def test_seed_journey_lookup_uses_customer_and_journey_together(self):
        rows = {name: [] for name in ("CRM", "Inventory", "Products", "Promotions", "Policy", "Personal", "source_order", "customer_journey", "session")}
        rows["customer_journey"] = [
            {"customer_id": "C1", "journey_id": "J1", "overall_goal": "first"},
            {"customer_id": "C2", "journey_id": "J1", "overall_goal": "second"},
        ]
        data = SeedData(rows)
        self.assertEqual(data.journey_for({"customer_id": "C1", "journey_id": "J1"})["overall_goal"], "first")
        self.assertEqual(data.journey_for({"customer_id": "C2", "journey_id": "J1"})["overall_goal"], "second")
        rows["customer_journey"].append(copy.deepcopy(rows["customer_journey"][0]))
        with self.assertRaises(ValueError):
            SeedData(rows)


if __name__ == "__main__":
    unittest.main()
