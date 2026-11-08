"""Offline upload orchestration; no sales graph, tools, session or memory writes."""
from __future__ import annotations

import asyncio
import time
from typing import BinaryIO

from ecommerce_callcenter_agent.audio.contracts import (
    ASRHypothesis, ASRMetadata, AudioMetadata, AudioProcessingResult, AudioResponse,
    AudioSegment, AudioTiming,
)
from ecommerce_callcenter_agent.audio.recognition import LocalRecognizer
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive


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
    def __init__(self, recognizer: LocalRecognizer, *, client, model: str = "fast"):
        self.recognizer = recognizer
        self.client = client
        self.model = model

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        """Return safe presentation plus a restricted-local hypothesis for evaluation.

        Consumers must serialize only ``response`` to HTTP/logs. ``hypothesis`` is
        deliberately explicit and is intended for a future authorized ASR runner.
        """
        started = time.perf_counter()
        recognition = await _recognize(self.recognizer, file)
        prepared_at = time.perf_counter()
        vault = PIIVault()
        prepared = await prepare_and_perceive(
            recognition.text, metadata.recording_id, metadata.call_date,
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
            text=prepared.source_text,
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
                total_seconds=time.perf_counter() - started,
            ),
        )
        return AudioProcessingResult(
            response=response,
            hypothesis=ASRHypothesis(text=recognition.text, entities=entities),
        )
