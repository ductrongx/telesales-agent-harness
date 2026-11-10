"""Offline upload orchestration; no sales graph, tools, session or memory writes."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import BinaryIO

from ecommerce_callcenter_agent.audio.contracts import (
    ASRHypothesis, ASRMetadata, AudioMetadata, AudioProcessingResult, AudioResponse,
    AudioSegment, AudioTiming, AudioTranscription,
)
from ecommerce_callcenter_agent.audio.corrections import DEFAULT_CORRECTIONS_PATH, ProductNameCorrector
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.audio.postprocess import postprocess_transcript
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive
from ecommerce_callcenter_agent.perception.audio_text import protect_audio_text


async def _recognize(recognizer: LocalRecognizer, file: BinaryIO):
    # Native inference cannot be killed safely. Wait for it on cancellation so the
    # HTTP owner never closes/reuses a spooled file while a worker is reading it.
    worker = asyncio.create_task(asyncio.to_thread(recognizer.transcribe, file))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        try:
            await worker
        except Exception:
            pass
        raise


class AudioPipeline:
    def __init__(self, recognizer: LocalRecognizer, *, client, model: str = "fast",
                 corrections_path: Path = DEFAULT_CORRECTIONS_PATH):
        self.recognizer = recognizer
        self.client = client
        self.model = model
        self.corrector = ProductNameCorrector.from_json(corrections_path)

    async def transcribe(self, file: BinaryIO, metadata: AudioMetadata) -> AudioTranscription:
        """Recognize, apply declared pronunciation regexes, then defer to business ITN."""
        started = time.perf_counter()
        recognition = await _recognize(self.recognizer, file)
        text = postprocess_transcript(recognition.text, corrector=self.corrector)
        return AudioTranscription(recognition, text, time.perf_counter() - started)

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        """Return guarded HTTP data plus a trusted-local system ASR hypothesis."""
        return await self.perceive(await self.transcribe(file, metadata), metadata)

    async def perceive(self, transcript: AudioTranscription,
                       metadata: AudioMetadata) -> AudioProcessingResult:
        """Apply system-only ITN and extraction; retain step-1 text for WER/CER."""
        recognition = transcript.recognition
        prepared_at = time.perf_counter()
        vault = PIIVault()
        prepared = await prepare_and_perceive(
            transcript.text, metadata.recording_id, metadata.call_date,
            source="audio", recent_context=[], client=self.client, model=self.model,
            vault=vault,
        )
        # Canonical projection, not a second extraction. Repeated distinct values
        # remain in spoken order, allowing scorers/consumers to select their policy.
        occurrences: dict[str, list] = {}
        for entity in prepared.perception.entities:
            name = {"phone_ref": "phone", "price_quoted_vnd": "price_vnd"}.get(entity.name, entity.name)
            value = entity.value
            if name == "phone":
                value = vault.resolve(value, "PHONE") if isinstance(value, str) else None
                if value is None:
                    continue
            values = occurrences.setdefault(name, [])
            if not any(type(value) is type(existing) and value == existing for existing in values):
                values.append(value)
        entities = {name: values[0] if len(values) == 1 else values
                    for name, values in occurrences.items()}
        response = AudioResponse(
            recording_id=metadata.recording_id,
            text=protect_audio_text(recognition.text, vault),
            normalized_text=prepared.canonical_text,
            perception=prepared.perception,
            segments=[AudioSegment(start=float(segment.start), end=float(segment.end))
                      for segment in recognition.segments],
            asr=ASRMetadata(model=recognition.model, language=recognition.language,
                            duration_seconds=recognition.duration_seconds,
                            sample_rate=recognition.sample_rate),
            timing=AudioTiming(
                decode_seconds=recognition.decode_seconds,
                asr_seconds=recognition.asr_seconds,
                preparation_extraction_seconds=time.perf_counter() - prepared_at,
                total_seconds=transcript.elapsed_seconds + time.perf_counter() - prepared_at,
            ),
        )
        return AudioProcessingResult(
            response=response,
            hypothesis=ASRHypothesis(text=transcript.text, entities=entities),
        )
