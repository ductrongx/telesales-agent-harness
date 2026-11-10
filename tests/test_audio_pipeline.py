"""Offline audio behavior: trusted evaluation, HTTP privacy and safe failures."""
import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
from importlib.util import find_spec
import json
import re
import threading
import unittest

import httpx
from litellm import ModelResponse

from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.audio.contracts import AudioMetadata
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.recognition import (
    LocalRecognizer, RecognitionError, RecognitionResult, RecognitionSegment,
)


SPOKEN_PHONE = "không chín tám hai ba bốn năm sáu bảy tám"
TEXT = f"Ngân sách dưới năm triệu. Số điện thoại {SPOKEN_PHONE}. Chiều mai gọi lại."


class RecordingRecognizer:
    def transcribe(self, file):
        return RecognitionResult(
            text=TEXT, segments=(RecognitionSegment(0.0, 8.0, TEXT),),
            duration_seconds=8.0, sample_rate=16000, model="small", language="vi",
            decode_seconds=0.01, asr_seconds=0.02,
        )


class RecordingClient:
    def __init__(self):
        self.payloads = []

    async def acompletion(self, *, messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        self.payloads.append(payload)
        token = re.search(r"\[\[PHONE_\d+\]\]", payload["text"]).group()
        source = payload["turn_id"]
        entities = [
            {"name": "budget_vnd", "value": 5000000, "source_text": "dưới năm triệu",
             "source_turn_id": source},
            {"name": "phone_ref", "value": token, "source_text": token,
             "source_turn_id": source},
        ]
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
            "intent": "callback", "entities": entities, "uncertainties": []})}}])


class AudioPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_trusted_prediction_resolves_phone_but_public_views_and_model_do_not_leak_it(self):
        client = RecordingClient()
        result = await AudioPipeline(RecordingRecognizer(), client=client).process(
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
        pipeline = AudioPipeline(RecordingRecognizer(), client=RecordingClient())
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
