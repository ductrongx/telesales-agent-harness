"""Offline audio behavior: trusted evaluation, HTTP privacy and safe failures."""
import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
from importlib.util import find_spec
import json
import re
import threading
import unittest
from uuid import UUID

import httpx
from litellm import ModelResponse

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata
from ecommerce_callcenter_agent.audio.diarization import DiarizationInterval
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline, _local_order_ids
from ecommerce_callcenter_agent.agent.contracts import Entity
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.audio.entities import aggregate_entities, project_entities
from ecommerce_callcenter_agent.audio.recognition import (
    LocalRecognizer, RecognitionError, RecognitionResult, RecognitionSegment, RecognitionWord,
)


SPOKEN_PHONE = "không chín tám hai ba bốn năm sáu bảy tám"
TEXT = f"Ngân sách dưới năm triệu. Số điện thoại {SPOKEN_PHONE}. Chiều mai gọi lại."


class RecordingRecognizer:
    def transcribe(self, file):
        return RecognitionResult(
            text=TEXT, segments=(RecognitionSegment(0.0, 8.0, TEXT),),
            duration_seconds=8.0, sample_rate=16000, model="small", language="vi",
            decode_seconds=0.01, asr_seconds=0.02,
            words=(RecognitionWord(0.0, 8.0, TEXT),), audio=object(),
        )


class RecordingDiarizer:
    def diarize(self, audio, sample_rate):
        return (DiarizationInterval(0.0, 8.0, "speaker_0"),)


class RecordingClient:
    def __init__(self):
        self.payloads = []

    async def acompletion(self, *, messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        self.payloads.append(payload)
        text = payload["text"]
        token = re.search(r"\[\[PHONE_\d+\]\]", text)
        entities = [{"name": "budget_vnd", "value": 5000000, "source_text": "dưới năm triệu",
                     "source_turn_id": "recording"}]
        if token:
            entities.append({"name": "phone_ref", "value": token.group(), "source_text": token.group(),
                             "source_turn_id": "recording"})
        return ModelResponse(choices=[{"message": {"role": "assistant",
            "content": json.dumps({"intent": "callback", "entities": entities,
                                   "uncertainties": []})}}])


class AudioPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_trusted_prediction_resolves_phone_but_public_views_and_model_do_not_leak_it(self):
        client = RecordingClient()
        result = await AudioPipeline(RecordingRecognizer(), client=client,
                                     diarizer=RecordingDiarizer()).process(
            BytesIO(b"audio"), AudioMetadata(recording_id="recording-a", channel="hotline", call_date="2026-10-20"))
        public = result.response.model_dump_json()
        model_input = json.dumps(client.payloads, ensure_ascii=False)
        self.assertNotIn(SPOKEN_PHONE, public)
        self.assertNotIn(SPOKEN_PHONE, model_input)
        self.assertNotIn("0982345678", public)
        self.assertNotIn("0982345678", model_input)
        self.assertEqual(result.hypothesis.entities["phone"], "0982345678")
        self.assertEqual(result.hypothesis.entities["budget_vnd"], 5000000)
        self.assertIn("dưới", result.response.normalized_text)
        self.assertIn("2026-10-21", result.response.normalized_text)
        self.assertIn("Chiều mai", result.hypothesis.text)
        self.assertNotIn("2026-10-21", result.hypothesis.text)
        self.assertNotIn("5000000", result.hypothesis.text)
        self.assertNotIn(SPOKEN_PHONE, repr(result))

    async def test_whisper_spacing_preserves_money_and_exact_evidence(self):
        class WordRecognizer(RecordingRecognizer):
            def transcribe(self, file):
                from dataclasses import replace
                tokens = (" Giá", " 6", ",890", ".000", " đồng.", " Chọn", " 1,", " 2", " hoặc", " 3.")
                return replace(
                    super().transcribe(file), text="".join(tokens).strip(),
                    words=tuple(RecognitionWord(i * 0.3, (i + 1) * 0.3, word)
                                for i, word in enumerate(tokens)),
                )

        class PriceClient:
            async def acompletion(self, *, messages, **kwargs):
                payload = json.loads(messages[-1]["content"])
                self.source = payload["text"]
                self.clean = payload["cleaned_text"]
                # Ordinary-space evidence must match the stable source exactly.
                entities = [
                    {"name": "price_vnd", "value": value,
                     "source_turn_id": "recording", "source_text": "6,890.000 đồng"}
                    for value in (6890000, 9990000)
                ]
                return ModelResponse(choices=[{"message": {"role": "assistant",
                    "content": json.dumps({"intent": "price", "entities": entities,
                                           "uncertainties": []})}}])

        client = PriceClient()
        result = await AudioPipeline(
            WordRecognizer(), client=client, diarizer=RecordingDiarizer(),
        ).process(BytesIO(b"audio"), AudioMetadata(
            recording_id="price-spacing", channel="hotline", call_date="2026-10-15"))
        self.assertEqual(client.source, "Giá 6,890.000 đồng. Chọn 1, 2 hoặc 3.")
        self.assertEqual(client.clean, "Giá 6890000 đồng. Chọn 1, 2 hoặc 3.")
        self.assertEqual(result.hypothesis.entities["price_vnd"], 6890000)
        self.assertIn("6,890.000", result.hypothesis.turns[0]["text"])
        self.assertIn("6890000 đồng", result.response.turns[0].normalized_text)
        self.assertTrue(any("giá trị tiền" in reason
                            for reason in result.response.perception.uncertainties))

    async def test_spoken_phone_split_across_turns_stays_private_and_uses_opaque_turn_ids(self):
        first = ("không", "chín", "tám", "hai", "ba")
        second = ("bốn", "năm", "sáu", "bảy", "tám")
        words = [RecognitionWord(0.1, 0.7, "Số điện thoại")]
        words.extend(RecognitionWord(2.0 + 0.15*i, 2.1 + 0.15*i, word) for i, word in enumerate(first))
        words.extend(RecognitionWord(5.0 + 0.15*i, 5.1 + 0.15*i, word) for i, word in enumerate(second))
        transcript_text = "Số điện thoại " + " ".join((*first, *second))

        class SplitRecognizer:
            def transcribe(self, file):
                return RecognitionResult(
                    text=transcript_text, segments=(RecognitionSegment(0.0, 7.0, transcript_text),),
                    duration_seconds=7.0, sample_rate=16000, model="small", language="vi",
                    decode_seconds=0.01, asr_seconds=0.02, words=tuple(words), audio=object(),
                )

        class SplitDiarizer:
            def diarize(self, audio, sample_rate):
                return (DiarizationInterval(0.0, 1.0, "speaker_0"),
                        DiarizationInterval(2.0, 3.0, "speaker_0"),
                        DiarizationInterval(5.0, 6.0, "speaker_0"))

        class BatchClient:
            def __init__(self):
                self.payloads = []

            async def acompletion(self, *, messages, **kwargs):
                payload = json.loads(messages[-1]["content"])
                self.payloads.append(payload)
                return ModelResponse(choices=[{"message": {"role": "assistant",
                    "content": json.dumps({"intent": "unknown", "entities": [],
                                           "uncertainties": []})}}])

        client = BatchClient()
        result = await AudioPipeline(SplitRecognizer(), client=client,
                                     diarizer=SplitDiarizer()).process(
            BytesIO(b"audio"), AudioMetadata(recording_id="recording-split", channel="hotline",
                                             call_date="2026-10-20"))
        public = result.response.model_dump_json()
        model_input = json.dumps(client.payloads, ensure_ascii=False)
        self.assertNotIn(SPOKEN_PHONE, public + model_input)
        self.assertNotIn("không chín tám hai ba", public + model_input)
        self.assertEqual(len(client.payloads), 1)
        self.assertEqual(len(result.response.turns), 3)
        self.assertTrue(all(str(UUID(turn.turn_id)) == turn.turn_id for turn in result.response.turns))
        self.assertTrue(all(turn.role == "unknown" for turn in result.response.turns))

    async def test_cancelled_recognition_finishes_reading_before_file_owner_can_close_it(self):
        entered, release = threading.Event(), threading.Event()
        file = BytesIO(b"audio")
        reads = []
        class SlowRecognizer:
            def transcribe(self, stream):
                entered.set()
                release.wait(5)
                reads.append(stream.read())
                raise RecognitionError("no_speech", "No speech")
        task = asyncio.create_task(AudioPipeline(SlowRecognizer(), client=None).process(
            file, AudioMetadata(recording_id="recording-a", channel="hotline", call_date="2026-10-20")))
        await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        file.close()
        self.assertEqual(reads, [b"audio"])

    @unittest.skipUnless(find_spec("av") and find_spec("numpy"), "Install the audio extra")
    async def test_corrupt_audio_fails_before_extraction(self):
        pipeline = AudioPipeline(LocalRecognizer(), client=None)
        with self.assertRaises(RecognitionError) as failure:
            await pipeline.process(BytesIO(b"RIFF-not-a-real-audio"), AudioMetadata(
                recording_id="recording-a", channel="hotline", call_date="2026-10-20"))
        self.assertEqual(failure.exception.code, "invalid_audio")

    async def test_upload_success_does_not_execute_sales_runtime_or_publish_raw_hypothesis(self):
        class ForbiddenRuntime:
            async def run(self, *args, **kwargs):
                raise AssertionError("Offline recordings must not execute sales runtime")
        pipeline = AudioPipeline(RecordingRecognizer(), client=RecordingClient(),
                                 diarizer=RecordingDiarizer())
        @asynccontextmanager
        async def services(settings):
            yield Services(runtime=ForbiddenRuntime(), audio=pipeline)
        app = create_app(Settings(), service_factory=services)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                response = await http.post("/perception/audio", files={
                    "file": ("../../private.wav", b"audio", "audio/wav"),
                    "metadata": (None, json.dumps({"recording_id": "recording-a", "channel": "hotline", "call_date": "2026-10-20"})),
                })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "completed")
        self.assertNotIn("hypothesis", response.json())
        self.assertNotIn(SPOKEN_PHONE, response.text)
        self.assertNotIn("0982345678", response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")

    async def test_resampled_audio_keeps_speaker_labels_at_original_recording_end(self):
        from dataclasses import replace
        import numpy as np

        class ResampledRecognizer(RecordingRecognizer):
            def transcribe(self, file):
                return replace(
                    super().transcribe(file), text="Xin chào", sample_rate=22050,
                    audio=np.zeros(8 * 16000, dtype=np.float32),
                    words=(RecognitionWord(0.0, 1.0, "Xin"),
                           RecognitionWord(7.0, 8.0, "chào")),
                )

        class DurationDiarizer:
            def diarize(self, audio, sample_rate):
                return (DiarizationInterval(0.0, len(audio) / sample_rate, "speaker_0"),)

        result = await AudioPipeline(
            ResampledRecognizer(), client=RecordingClient(), diarizer=DurationDiarizer(),
        ).process(BytesIO(b"audio"), AudioMetadata(
            recording_id="resampled-recording", channel="hotline", call_date="2026-10-20"))
        self.assertEqual({turn.speaker_id for turn in result.response.turns}, {"speaker_0"})
        self.assertEqual(result.response.turns[-1].end, 8.0)
        self.assertEqual(result.response.asr.sample_rate, 22050)
    def test_typed_private_entity_projection_and_stable_recording_aggregation(self):
        vault = PIIVault()
        address = vault.token("12 Private Street", "ADDR")
        name = vault.token("Nguyen An", "NAME")
        email = vault.token("an@example.com", "EMAIL")
        social = vault.token("zalo-private-id", "ZALO")

        def entity(slot, value):
            return Entity(name=slot, value=value, source_turn_id="t1", source_text=value)

        masked = [
            entity("shipping_address", address), entity("name_ref", name),
            entity("email", email), entity("zalo_id_ref", social),
            entity("delivery_address", "[[PHONE_999]]"),
            entity("fb_id_ref", address), entity("custom_slot", address),
        ]
        projected = project_entities(masked, vault)
        self.assertEqual(projected, {
            "address": "12 Private Street", "customer_name": "Nguyen An",
            "email": "an@example.com", "zalo_id": "zalo-private-id",
        })
        self.assertEqual(masked[0].value, address)
        combined = aggregate_entities([projected, {
            "address": "12 Private Street", "customer_name": "Different Name",
            "quantity": 1,
        }, {"quantity": True}])
        self.assertEqual(combined["address"], "12 Private Street")
        self.assertEqual(combined["customer_name"], ["Nguyen An", "Different Name"])
        self.assertEqual(combined["quantity"], [1, True])

    async def test_private_fields_restore_only_in_trusted_turn_and_recording_views(self):
        from dataclasses import replace
        text = "tôi tên là Nguyen An; địa chỉ: 12 Private Street; email an@example.com"

        class PrivateRecognizer(RecordingRecognizer):
            def transcribe(self, file):
                return replace(super().transcribe(file), text=text,
                               words=(RecognitionWord(0.0, 8.0, text),))

        class PrivateClient:
            async def acompletion(self, *, messages, **kwargs):
                self.sent = json.dumps(messages, ensure_ascii=False)
                payload = json.loads(messages[-1]["content"])
                text = payload["text"]
                entities = []
                for kind, slot in (("NAME", "name_ref"), ("ADDR", "address_ref"), ("EMAIL", "email_ref")):
                    token = re.search(r"\[\[" + kind + r"_\d+\]\]", text).group()
                    entities.append({"name": slot, "value": token, "source_text": token,
                                     "source_turn_id": "recording"})
                return ModelResponse(choices=[{"message": {
                    "role": "assistant", "content": json.dumps({"intent": "contact",
                                                                "entities": entities,
                                                                "uncertainties": []})}}])

        client = PrivateClient()
        result = await AudioPipeline(PrivateRecognizer(), client=client,
                                     diarizer=RecordingDiarizer()).process(
            BytesIO(b"audio"), AudioMetadata(recording_id="private-fields", channel="hotline",
                                             call_date="2026-10-20"))
        expected = {"customer_name": "Nguyen An", "address": "12 Private Street", "email": "an@example.com"}
        self.assertEqual(result.hypothesis.entities, expected)
        self.assertEqual(result.hypothesis.turns[0]["entities"], expected)
        public = result.response.model_dump_json()
        for raw in expected.values():
            self.assertNotIn(raw, public)
            self.assertNotIn(raw, client.sent)

    async def test_grouped_whisper_prices_are_not_masked_as_phone_fragments(self):
        from dataclasses import replace
        text = "AirPure giá 5.200.000, AirPure Mini giá 2.190.000"

        class GroupedRecognizer(RecordingRecognizer):
            def transcribe(self, file):
                return replace(super().transcribe(file), text=text,
                               words=(RecognitionWord(0.0, 8.0, text),))

        class UnavailableClient:
            async def acompletion(self, **kwargs):
                raise RuntimeError("model unavailable")

        result = await AudioPipeline(GroupedRecognizer(), client=UnavailableClient(),
                                     diarizer=RecordingDiarizer()).process(
            BytesIO(b"audio"), AudioMetadata(recording_id="grouped-money", channel="hotline",
                                             call_date="2026-10-20"))
        self.assertEqual(result.hypothesis.entities["price_vnd"], [5200000, 2190000])
        self.assertNotIn("[[PRIVATE_", result.response.normalized_text)
        self.assertIn("5200000 đồng", result.response.normalized_text)


class SpokenNumberProtectionTests(unittest.TestCase):
    def test_explicit_spelled_src_order_ids_are_recovered(self):
        self.assertEqual(_local_order_ids(
            "src g\u1ea1ch ngang \u00f4 \u0111\u00ea g\u1ea1ch ngang x\u00ea "
            "kh\u00f4ng m\u1ed9t s\u00e1u g\u1ea1ch ngang kh\u00f4ng m\u1ed9t"),
            ["SRC-OD-C016-01"],
        )
        self.assertEqual(_local_order_ids(
            "m\u00e3 \u0111\u01a1n \u00e9t e r\u1edd x\u00ea g\u1ea1ch \u00f4z "
            "g\u1ea1ch x\u00ea kh\u00f4ng m\u1ed9t t\u00e1m g\u1ea1ch kh\u00f4ng m\u1ed9t"),
            ["SRC-OD-C018-01"],
        )

    def test_spoken_money_is_not_masked_but_phone_digit_runs_are(self):
        from ecommerce_callcenter_agent.audio.pipeline import _protect_turn_number_runs
        vault = PIIVault()
        # Compound money/number amounts keep their words for the ITN layer.
        self.assertEqual(
            _protect_turn_number_runs("tổng tiền về gần năm trăm sáu mươi nghìn", vault),
            "tổng tiền về gần năm trăm sáu mươi nghìn")
        self.assertEqual(
            _protect_turn_number_runs("giá năm trăm chín mươi nghìn", vault),
            "giá năm trăm chín mươi nghìn")
        # Bare digit runs without a compound marker are phone fragments -> masked.
        self.assertIn("[[PRIVATE_", _protect_turn_number_runs("số là không chín tám hai ba", vault))

    def test_grouped_digit_amount_with_trailing_negation_is_not_masked(self):
        from ecommerce_callcenter_agent.audio.pipeline import _protect_turn_number_runs
        vault = PIIVault()
        # Whisper renders "năm trăm sáu mươi nghìn" as "560.000" and may append the
        # negation "không"; the separator marks a grouped amount, never a phone.
        self.assertEqual(
            _protect_turn_number_runs("tổng tiền về gần 560.000 không ạ", vault),
            "tổng tiền về gần 560.000 không ạ")
        self.assertEqual(
            _protect_turn_number_runs("giá 6.890.000 đồng", vault),
            "giá 6.890.000 đồng")

    def test_complete_grouped_phone_uses_canonical_phone_token(self):
        from ecommerce_callcenter_agent.audio.pipeline import _protect_turn_number_runs
        for raw in ("098-234-5678", "098.234.5678", "+84 98 234 5678", "0084 98 234 5678"):
            with self.subTest(raw=raw):
                vault = PIIVault()
                protected = _protect_turn_number_runs("điện thoại " + raw, vault)
                token = re.search(r"\[\[PHONE_\d+\]\]", protected).group()
                self.assertEqual(vault.resolve(token, "PHONE"), "0982345678")
                self.assertNotIn(raw, protected)
                self.assertEqual(vault.redact(raw), token)

    def test_spoken_full_phone_groups_and_incomplete_group_are_private(self):
        from ecommerce_callcenter_agent.audio.pipeline import _protect_turn_number_runs
        vault = PIIVault()
        protected = _protect_turn_number_runs(
            "không chín tám-hai ba bốn-năm sáu bảy tám", vault)
        token = re.search(r"\[\[PHONE_\d+\]\]", protected).group()
        self.assertEqual(vault.resolve(token, "PHONE"), "0982345678")
        for raw in ("không chín tám-hai ba", "không.chín.tám-hai.ba", "098-234-56"):
            fragment = _protect_turn_number_runs(raw, vault)
            self.assertIn("[[PRIVATE_", fragment)
            self.assertNotIn(raw, fragment)


if __name__ == "__main__":
    unittest.main()
