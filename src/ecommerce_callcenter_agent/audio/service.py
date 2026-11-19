"""Single entry point of the offline audio flow for the API and scripts.

Runs ASR, diarization and audio extraction. It does not run the sales agent, tools, sessions or memory.
"""
from __future__ import annotations

from typing import BinaryIO

from ecommerce_callcenter_agent.audio.contracts import AudioMetadata, AudioProcessingResult
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline


class AudioService:
    def __init__(self, pipeline: AudioPipeline):
        self.pipeline = pipeline

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        return await self.pipeline.process(file, metadata)
