"""Offline-recording extraction: behaviour snapshot and API wiring (no live model)."""
import json
import unittest

from litellm import ModelResponse

from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.pipeline import RecordingTurn, prepare_recording


def _entity(name, value, text):
    return {"name": name, "value": value, "source_turn_id": "recording",
            "source_text": text, "polarity": "assert"}


class _SnapshotClient:
    """Fixed flat answer for the whole recording, like the real batch request returns."""

    def __init__(self):
        self.calls = []

    async def acompletion(self, *, messages, **kwargs):
        self.calls.append(json.loads(messages[-1]["content"]))
        result = {
            "intent": "inquiry",
            "entities": [
                _entity("sku", "SKU-AP-X", "AirPure X"),
                _entity("budget_vnd", 5000000, "không quá 5 triệu"),
                _entity("blocker", "can hoi vo", "để anh hỏi vợ đã"),
            ],
            "uncertainties": [],
            "draft_rejections": [{"draft_id": 1, "source_text": "Số của tôi [[PHONE_1]]",
                                  "reason": "wrong_context"}],
        }
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": json.dumps(result)}}])


def _e(name, value, text, turn):
    return {"name": name, "value": value, "source_text": text,
            "source_turn_id": turn, "polarity": "assert"}


EXPECTED_AGGREGATE = {
    "intent": "recording",
    "entities": [
        _e("sku", "SKU-AP-X", "AirPure X", "t1"),
        _e("budget_vnd", 5000000, "không quá 5 triệu", "t1"),
        _e("blocker", "can hoi vo", "để anh hỏi vợ đã", "t2"),
        _e("price_vnd", 4890000, "bốn triệu tám trăm chín mươi nghìn đồng", "t2"),
    ],
    "uncertainties": ["hybrid: draft 1 rejected (wrong_context)"],
}
EXPECTED_TURNS = {
    "t1": {
        "intent": "inquiry",
        "entities": [
            _e("sku", "SKU-AP-X", "AirPure X", "t1"),
            _e("budget_vnd", 5000000, "không quá 5 triệu", "t1"),
        ],
        "uncertainties": ["hybrid: draft 1 rejected (wrong_context)"],
    },
    "t2": {
        "intent": "inquiry",
        "entities": [
            _e("blocker", "can hoi vo", "để anh hỏi vợ đã", "t2"),
            _e("price_vnd", 4890000, "bốn triệu tám trăm chín mươi nghìn đồng", "t2"),
        ],
        "uncertainties": [],
    },
}
EXPECTED_SOURCE = (
    "Anh muốn mua máy lọc không khí AirPure X, ngân sách không quá 5 triệu. "
    "Số của tôi [[PHONE_1]].\n"
    "Giá bốn triệu tám trăm chín mươi nghìn đồng, để anh hỏi vợ đã.")
EXPECTED_CANONICAL = (
    "Anh muốn mua máy lọc không khí AirPure X, ngân sách không quá 5000000 đồng. "
    "Số của tôi [[PHONE_1]].\n"
    "Giá 4890000 đồng, để anh hỏi vợ đã.")


class RecordingSnapshotTest(unittest.IsolatedAsyncioTestCase):
    """The refactor that moved recording extraction under ``audio/`` must change nothing."""

    async def test_prepare_recording_output_is_unchanged(self):
        client = _SnapshotClient()
        prepared = await prepare_recording(
            [RecordingTurn("t1", "Anh muốn mua máy lọc không khí AirPure X, "
                                 "ngân sách không quá 5 triệu. Số của tôi 0912345678."),
             RecordingTurn("t2", "Giá bốn triệu tám trăm chín mươi nghìn đồng, "
                                 "để anh hỏi vợ đã.")],
            "rec-1", "2026-10-15", client=client, model="fast", vault=PIIVault())
        self.assertEqual(len(client.calls), 1)
        self.assertNotIn("0912345678", json.dumps(client.calls[0], ensure_ascii=False))
        self.assertEqual(prepared.perception.model_dump(mode="json"), EXPECTED_AGGREGATE)
        self.assertEqual({k: v.perception.model_dump(mode="json")
                          for k, v in prepared.turns.items()}, EXPECTED_TURNS)
        self.assertEqual(prepared.source_text, EXPECTED_SOURCE)
        self.assertEqual(prepared.canonical_text, EXPECTED_CANONICAL)


if __name__ == "__main__":
    unittest.main()
