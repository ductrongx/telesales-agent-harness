"""Single entry point of the offline audio flow for the API and scripts.

Runs ASR, diarization and audio extraction. It does not run the sales agent, tools, sessions or memory.
"""
from __future__ import annotations

import asyncio
from typing import BinaryIO

from ecommerce_callcenter_agent.audio.contracts import AudioMetadata, AudioProcessingResult
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline


class AudioBusyError(Exception):
    """The bounded offline upload queue is full."""


class AudioService:
    def __init__(self, pipeline: AudioPipeline, *, max_concurrent: int = 1,
                 max_waiting: int = 2):
        if max_concurrent < 1 or max_waiting < 0:
            raise ValueError("Invalid offline audio concurrency limits")
        self.pipeline = pipeline
        self._slots = asyncio.Semaphore(max_concurrent)
        self._limit = max_concurrent + max_waiting
        self._admission = asyncio.Lock()
        self._admitted = 0

    async def process(self, file: BinaryIO, metadata: AudioMetadata) -> AudioProcessingResult:
        async with self._admission:
            if self._admitted >= self._limit:
                raise AudioBusyError("Offline audio queue full")
            self._admitted += 1
        try:
            async with self._slots:
                return await self.pipeline.process(file, metadata)
        finally:
            async with self._admission:
                self._admitted -= 1
