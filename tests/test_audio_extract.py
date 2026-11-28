"""Offline-recording extraction: behaviour snapshot and API wiring (no live model)."""
import json
import unittest
from contextlib import asynccontextmanager
from copy import deepcopy

import httpx
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import (
    ASRHypothesis, ASRMetadata, AudioProcessingResult, AudioResponse, AudioSegment, AudioTiming,
    AudioTurn,
)
from ecommerce_callcenter_agent.audio.recording import RecordingTurn, prepare_recording
from ecommerce_callcenter_agent.guardrails.pii import PIIVault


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
        _e("product_name", "Máy lọc không khí AirPure X", "AirPure X", "t1"),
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
            _e("product_name", "Máy lọc không khí AirPure X", "AirPure X", "t1"),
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

    async def test_prepare_recording_expands_grounded_sku_to_catalog_name(self):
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


def output(*entities, intent="product_search", uncertainties=None):
    return {"intent": intent, "entities": list(entities), "uncertainties": uncertainties or [],
            "draft_rejections": []}


def entity(name, value, text, turn="t1"):
    return {"name": name, "value": value, "source_turn_id": turn, "source_text": text,
            "polarity": "assert"}


class RecordingClient:
    def __init__(self, response_factory=None):
        self.response_factory = response_factory
        self.messages = None

    async def acompletion(self, *, messages, **kwargs):
        self.messages = deepcopy(messages)
        payload = json.loads(messages[-1]["content"])
        result = self.response_factory(payload) if self.response_factory else {"turns": []}
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": json.dumps(result)}}])


class RecordingExtractionTests(unittest.IsolatedAsyncioTestCase):
    """Moved from tests/test_perception.py when recording extraction became the audio flow's own."""

    async def test_recording_money_cannot_invent_a_missing_magnitude(self):
        text = "Giá 4 triệu 890.000 đồng, cao hơn 310."
        client = RecordingClient(lambda payload: output(
            entity("price_vnd", 4890000, "4 triệu 890.000 đồng", "recording"),
            entity("price_difference_vnd", 310000, "cao hơn 310", "recording"),
        ))
        result = await prepare_recording(
            [RecordingTurn("t1", text)], "recording", "2026-10-15",
            client=client, vault=PIIVault(),
        )
        self.assertEqual([(e.name, e.value) for e in result.perception.entities],
                         [("price_vnd", 4890000)])

    async def test_recording_batch_masks_phone_before_one_request_and_preserves_turns(self):
        raw_phone = "0912345678"
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("category", "product", "AirPure X", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", f"Số của tôi {raw_phone}"),
             RecordingTurn("r2", "Mẫu máy lọc AirPure X")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        sent = client.messages[-1]["content"]
        self.assertNotIn(raw_phone, sent)
        self.assertIn("[[PHONE_1]]", sent)
        self.assertEqual(set(prepared.turns), {"r1", "r2"})
        # "AirPure X" lives in r2's text, so deterministic attribution lands there.
        self.assertEqual(prepared.turns["r2"].perception.entities[0].source_turn_id, "r2")
        self.assertEqual(len(client.messages), 2)

    async def test_recording_batch_injects_candidates_and_accepts_candidate_sku(self):
        captured = {}
        def response(payload):
            captured["candidates_by_turn"] = payload.get("catalog_candidates_by_turn", [])
            # A SKU valid only via the candidate list (mangled evidence "EPX").
            return {"intent": "inquiry",
                    "entities": [entity("product_name", "EPX", "EPX", "recording"),
                                 entity("sku", "SKU-AP-X", "EPX", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "máy lọc không khí EPX")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        self.assertTrue(captured["candidates_by_turn"])
        self.assertEqual(captured["candidates_by_turn"][0]["turn_id"], "r1")
        self.assertIn("SKU-AP-X", {row["sku"] for row in captured["candidates_by_turn"][0]["candidates"]})
        names = [(e.name, e.value) for e in prepared.turns["r1"].perception.entities]
        self.assertIn(("sku", "SKU-AP-X"), names)

    async def test_recording_canonical_product_name_from_candidate_is_grounded(self):
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("product_name", "Pigeon", "Pison PPSU", "recording"),
                                 entity("sku", "SKU-MB-BOT", "Pison PPSU", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "bình sữa Pison PPSU 240ml")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        names = [(e.name, e.value) for e in prepared.turns["r1"].perception.entities]
        self.assertIn(("sku", "SKU-MB-BOT"), names)
        self.assertIn(("product_name", "Pigeon"), names)

    async def test_recording_batch_attributes_evidence_to_its_own_turn(self):
        def response(payload):
            return {"intent": "inquiry",
                    "entities": [entity("category", "product", "AirPure X", "recording")],
                    "uncertainties": []}
        client = RecordingClient(response)
        prepared = await prepare_recording(
            [RecordingTurn("r1", "AirPure X"), RecordingTurn("r2", "chào bạn")],
            "recording", "2026-10-15", client=client, vault=PIIVault())
        # "AirPure X" is only in r1, so the entity must land in r1, never r2.
        self.assertTrue(prepared.turns["r1"].perception.entities)
        self.assertEqual(prepared.turns["r2"].perception.entities, [])


class _FakeAudioService:
    """Stands in for AudioService: returns a fixed result and records what it was asked."""

    def __init__(self):
        self.seen = []

    async def process(self, file, metadata):
        self.seen.append((file.read(), metadata.recording_id))
        perception = PerceptionResult(intent="recording", entities=[], uncertainties=[])
        response = AudioResponse(
            recording_id=metadata.recording_id, text="xin chào", normalized_text="xin chào",
            perception=perception,
            segments=[AudioSegment(start=0.0, end=1.0, speaker_id="S1", role="unknown")],
            turns=[AudioTurn(turn_id="t1", start=0.0, end=1.0, speaker_id="S1", role="unknown",
                             text="xin chào", normalized_text="xin chào", perception=perception)],
            asr=ASRMetadata(model="fake", language="vi", duration_seconds=1.0, sample_rate=16000),
            timing=AudioTiming(decode_seconds=0.0, asr_seconds=0.0, diarization_seconds=0.0,
                               alignment_seconds=0.0, preparation_extraction_seconds=0.0,
                               total_seconds=0.0))
        return AudioProcessingResult(
            response=response,
            hypothesis=ASRHypothesis(text="RAW-HYPOTHESIS-TEXT", entities={}, turns=[]))


class _ForbiddenRuntime:
    async def run(self, *args, **kwargs):
        raise AssertionError("Offline recordings must not execute the sales runtime")


class AudioApiRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def _post(self, path, audio=b"audio", recording_id="recording-a"):
        audio_service = _FakeAudioService()

        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=_ForbiddenRuntime(), audio=audio_service)

        app = create_app(Settings(), service_factory=services)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
                response = await http.post(path, files={
                    "file": ("rec.wav", audio, "audio/wav"),
                    "metadata": (None, json.dumps({"recording_id": recording_id, "channel": "hotline",
                                                   "call_date": "2026-10-20"})),
                })
        return response, audio_service

    async def test_new_route_and_deprecated_alias_return_the_same_body(self):
        new, service_new = await self._post("/audio/recordings")
        old, service_old = await self._post("/perception/audio")
        self.assertEqual(new.status_code, 200)
        self.assertEqual(old.status_code, 200)
        self.assertEqual(new.json(), old.json())
        self.assertEqual(new.json()["status"], "completed")
        self.assertEqual(service_new.seen, [(b"audio", "recording-a")])
        self.assertEqual(service_old.seen, [(b"audio", "recording-a")])

    async def test_response_never_carries_the_raw_hypothesis(self):
        response, _ = await self._post("/audio/recordings")
        self.assertNotIn("hypothesis", response.json())
        self.assertNotIn("RAW-HYPOTHESIS-TEXT", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")

    async def test_upload_larger_than_the_json_limit_is_accepted_on_both_routes(self):
        # The safety middleware adds the upload allowance per path; a route missing from it would
        # reject any real recording with 413 because it would only get the small JSON allowance.
        payload = b"a" * (Settings().json_max_bytes * 2)
        for path in ("/audio/recordings", "/perception/audio"):
            with self.subTest(path=path):
                response, service = await self._post(path, audio=payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(service.seen, [(payload, "recording-a")])

    async def test_unavailable_audio_service_is_a_503_on_the_new_route(self):
        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=_ForbiddenRuntime(), audio=None)

        app = create_app(Settings(), service_factory=services)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
                response = await http.post("/audio/recordings", files={
                    "file": ("rec.wav", b"audio", "audio/wav"),
                    "metadata": (None, json.dumps({"recording_id": "recording-a", "channel": "hotline",
                                                   "call_date": "2026-10-20"})),
                })
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
