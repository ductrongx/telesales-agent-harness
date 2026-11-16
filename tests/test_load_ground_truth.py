"""Behavioral boundaries for independent hotline ground-truth export."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dataset/genaration"))
import load_ground_truth as exporter
from schemas import GroundTruthDocument


WRITTEN = [
    {"idx": 1, "speaker": "C", "text": "Số tôi 0901234567. Tôi hỏi giá mẫu A, không chốt đơn."},
    {"idx": 2, "speaker": "A", "text": "Mẫu A giá 5tr2, mẫu B 4tr8. A vẫn 5tr2."},
]
SPOKEN = [
    {"idx": 1, "speaker": "C",
     "text": "Số tôi không chín không một hai ba bốn năm sáu bảy. Tôi hỏi giá mẫu a, không chốt đơn.",
     "entities": {"phone": "0901234567", "sku": "SKU-A"}},
    {"idx": 2, "speaker": "A",
     "text": "Mẫu a giá năm triệu hai trăm nghìn, mẫu bê bốn triệu tám trăm nghìn. A vẫn năm triệu hai trăm nghìn.",
     "entities": {"sku": ["SKU-A", "SKU-B"], "price_vnd": [5200000, 4800000]}},
]


class FakeLLM:
    def __init__(self, turns=None, faithful=True, issues=None, fail_call=None, score=5):
        self.turns = copy.deepcopy(SPOKEN if turns is None else turns)
        self.faithful, self.issues = faithful, issues or []
        self.fail_call, self.calls, self.closed = fail_call, 0, False
        self.score = score

    def complete_json(self, prompt, payload, schema):
        self.calls += 1
        if self.calls == self.fail_call:
            raise RuntimeError("provider unavailable")
        if schema is exporter._Fidelity:
            return schema.model_validate({
                "faithful": self.faithful, "issues": self.issues, "score": self.score,
                "summary": "Đạt" if self.faithful and not self.issues else "Cần sửa ground truth"})
        return schema.model_validate({"turns": self.turns})

    def close(self):
        self.closed = True


def conversation(session_id="S1", channel="hotline"):
    return {
        "customer_id": "C1", "name": "Nam", "honorific": "anh", "phone": "0901234567",
        "journey_id": f"J-{session_id}",
        "fb_id": None, "zalo_id": None, "region": "nam", "province_city": None,
        "district": None, "address_detail": None, "shared_phone_with": None, "orders": [],
        "sessions": [{
            "session_id": session_id, "journey_id": f"J-{session_id}", "session_index": 1,
            "channel": channel, "call_date": "2026-01-01", "scenario_type": "price_comparison",
            "persona_id": "khach_so_gia", "customer_gender": "m", "customer_region": "nam",
            "agent_gender": "f", "agent_region": "bac", "turns": copy.deepcopy(WRITTEN),
            "stop_reason": "customer_done",
        }],
    }


class ExportTests(unittest.TestCase):
    def setup_data(self, root, rows):
        originals = {}
        path = root / "conversation" / "conversations.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                        encoding="utf-8")
        originals[path] = path.read_bytes()
        products = root / "products.jsonl"
        products.write_text(
            '\n'.join(json.dumps({"sku": f"SKU-{name}", "name": name, "aliases": []})
                      for name in ("A", "B")), encoding="utf-8")
        return products, originals

    def test_hotline_export_preserves_source_and_btc_aggregates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, originals = self.setup_data(root, [conversation(), conversation("S2", "zalo")])
            doc = exporter.export(root, products=products, llm=FakeLLM())
            self.assertEqual([row.id for row in doc.dialogues], ["S1"])
            dialogue = doc.dialogues[0]
            self.assertEqual((dialogue.agent_gender, dialogue.agent_region), ("f", "nam"))
            self.assertEqual((dialogue.customer_gender, dialogue.customer_region), ("m", "nam"))
            self.assertEqual(dialogue.entities, {
                "phone": "0901234567", "sku": ["SKU-A", "SKU-B"], "price_vnd": [5200000, 4800000],
            })
            self.assertEqual(dialogue.entities_multi, ["sku", "price_vnd"])
            self.assertEqual(dialogue.full_text, " ".join(turn["text"] for turn in SPOKEN))
            self.assertEqual(dialogue.turns[0].entities["phone"], "0901234567")
            self.assertEqual(doc.reference_date, "2026-01-01")
            stored = GroundTruthDocument.model_validate_json((root / "asr/ground_truth.json").read_text(encoding="utf-8"))
            self.assertEqual(stored.model_dump(), doc.model_dump())
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_phonetic_brand_and_model_keep_canonical_entity_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = conversation()
            source["sessions"][0]["turns"] = [
                {"idx": 1, "speaker": "C", "text": "AirPure Y có còn hàng không?"},
                {"idx": 2, "speaker": "A", "text": "AirPure Y còn hàng ạ."},
            ]
            products, originals = self.setup_data(root, [source])
            products.write_text('{"sku":"SKU-AP-Y","name":"AirPure Y","aliases":[]}',
                                encoding="utf-8")
            turns = [
                {"idx": 1, "speaker": "C", "text": "e pia y có còn hàng không?",
                 "entities": {"sku": "SKU-AP-Y"}},
                {"idx": 2, "speaker": "A", "text": "e pia y còn hàng ạ.",
                 "entities": {"sku": "SKU-AP-Y", "in_stock": True}},
            ]
            doc = exporter.export(root, products=products, llm=FakeLLM(turns))
            self.assertEqual(doc.dialogues[0].entities, {"sku": "SKU-AP-Y", "in_stock": True})
            self.assertEqual(doc.dialogues[0].turns[0].text, "e pia y có còn hàng không?")
            self.assertNotIn("in_stock", doc.dialogues[0].turns[0].entities)
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_selection_and_dry_run_never_call_provider_or_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            products, _ = self.setup_data(root, [conversation(), conversation("S2", "zalo")])
            with patch.object(exporter, "JsonLLM", side_effect=AssertionError("unexpected API")):
                self.assertIsNone(exporter.export(root, products=products, dry_run=True))
                for selection, message in ((["missing"], "Unknown dialogue"), (["S2"], "not hotline")):
                    with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, message):
                        exporter.export(root, products=products, dialogue_ids=selection)
            self.assertFalse((root / "asr").exists())

    def test_invalid_turns_or_entity_labels_never_produce_output(self):
        invalid = []
        for key, value in (("invented", True), ("shipping_threshold_vnd", 2000000), ("sku", "SKU-UNKNOWN")):
            turns = copy.deepcopy(SPOKEN)
            turns[0]["entities"] = {key: value}
            invalid.append(turns)
        turns = copy.deepcopy(SPOKEN)
        turns[0]["text"] = "Số tôi 0901234567."
        invalid.append(turns)
        turns = copy.deepcopy(SPOKEN)
        turns[0]["speaker"] = "A"
        invalid.append(turns)
        invalid.extend([list(reversed(SPOKEN)), SPOKEN[:1]])
        for spelling in ("AirPure", "airpure", "COD", "X"):
            turns = copy.deepcopy(SPOKEN)
            turns[1]["text"] = f"Mẫu {spelling} giá năm triệu hai trăm nghìn."
            invalid.append(turns)
        for turns in invalid:
            with self.subTest(turns=turns), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                products, _ = self.setup_data(root, [conversation()])
                client = FakeLLM(turns)
                with self.assertRaises(ValueError):
                    exporter.export(root, products=products, llm=client)
                self.assertFalse((root / "asr/ground_truth.json").exists())
                self.assertTrue(client.closed)

    def test_fidelity_failure_and_later_provider_failure_keep_old_output(self):
        for client in (FakeLLM(faithful=False, issues=["number changed"]),
                       FakeLLM(faithful=True, issues=["negation lost"]), FakeLLM(fail_call=4)):
            with self.subTest(client=client), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                products, _ = self.setup_data(root, [conversation(), conversation("S2")])
                destination = root / "asr/ground_truth.json"
                exporter.export(root, products=products, llm=FakeLLM())
                original = destination.read_bytes()
                with self.assertRaises((ValueError, RuntimeError)):
                    exporter.export(root, products=products, llm=client, overwrite=True)
                self.assertEqual(destination.read_bytes(), original)
                summary = json.loads((destination.parent / exporter.REVIEW_SUMMARY).read_text(encoding="utf-8"))
                self.assertFalse(summary["all_passed"])
                self.assertTrue(summary["failed_sessions"])
                self.assertTrue(client.closed)

    def test_existing_output_duplicate_ids_and_empty_hotline_fail_before_api(self):
        cases = [([conversation()], ValueError, "Invalid JSON"),
                 ([conversation(), conversation()], ValueError, "Duplicate scenario"),
                 ([conversation(channel="facebook")], ValueError, "No hotline")]
        for rows, error, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                products, _ = self.setup_data(root, rows)
                if message == "Invalid JSON":
                    destination = root / "asr/ground_truth.json"
                    destination.parent.mkdir()
                    destination.write_text("previous", encoding="utf-8")
                with patch.object(exporter, "JsonLLM", side_effect=AssertionError("unexpected API")):
                    with self.assertRaisesRegex(error, message):
                        exporter.export(root, products=products)


if __name__ == "__main__":
    unittest.main()
