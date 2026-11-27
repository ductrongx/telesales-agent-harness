"""Staff on the microphone: a second WebRTC connection into the same call (design §8.1).

* what staff say is mixed into the customer's audio as it is (no TTS), and is also recognized so it lands in
  the transcript as ``staff`` words and goes through the copilot;
* what the customer says is played to staff.

Typed replies need none of this: they go through ``VoiceService.staff_say`` and the staff TTS voice.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import numpy as np

from .call import VoiceCall
from .config import VoiceConfig
from .metrics import TurnClock  # noqa: F401 - kept for symmetry with the customer pipeline
from .pipeline import (OUT_RATE, AudioEngine, BotVoiceTrack, Downsampler, _to_mono_resampler)
from .turn import Commit, TurnManager

LOGGER = logging.getLogger(__name__)

_EAR_LIMIT = OUT_RATE * 2 // 2        # 500 ms of 16-bit samples: older customer audio is dropped, not queued


class StaffPipeline:
    def __init__(self, call: VoiceCall, engine: AudioEngine, config: VoiceConfig, *,
                 to_customer: BotVoiceTrack, on_text: Callable[[str], Awaitable[None]],
                 on_closed: Callable[[], Awaitable[None]] | None = None,
                 connection_factory: Callable[[], Any] | None = None) -> None:
        self.call, self.engine, self.config = call, engine, config
        self._to_customer, self._on_text, self._on_closed = to_customer, on_text, on_closed
        self._connection_factory = connection_factory or self._default_connection
        self.connection: Any = None
        self.pc_id: str | None = None
        self.ear: BotVoiceTrack | None = None
        self.turns: TurnManager | None = None
        self._tasks: set[asyncio.Task] = set()
        self._closed = False

    def _default_connection(self):
        from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection

        return SmallWebRTCConnection(ice_servers=self.config.calls.ice_servers or None,
                                    connection_timeout_secs=self.config.calls.connect_timeout_s)

    async def accept(self, sdp: str, type: str) -> dict:  # noqa: A002 - the wire name
        vad = await asyncio.get_running_loop().run_in_executor(None, self.engine.vad_factory)
        if self._closed:
            raise RuntimeError("Staff audio closed during setup")
        self.turns = TurnManager(self.config.turn, self.config.stt, vad, None, self.engine.stt.transcribe,
                                 call_id=f"{self.call.call_id}-staff")
        self._to_mono = _to_mono_resampler()
        self._down = Downsampler()
        self.connection = self._connection_factory()
        for state in ("closed", "failed"):
            self.connection.event_handler(state)(self._ended)
        await self.connection.initialize(sdp, type)
        if self._closed:
            raise RuntimeError("Staff audio closed during setup")
        self.ear = BotVoiceTrack()
        self.connection.replace_audio_track(self.ear)
        await self.connection.connect()
        answer = self.connection.get_answer()
        if self._closed or answer is None:
            raise RuntimeError("WebRTC answer was not created")
        self.pc_id = answer["pc_id"]
        self._spawn(self._receive())
        return answer

    def hear(self, pcm48: np.ndarray) -> None:
        """Customer audio, played to staff."""
        if self.ear is None or self._closed:
            return
        if len(self.ear._buffer) > _EAR_LIMIT:
            self.ear.clear()
        self.ear.push(np.asarray(pcm48, np.int16).tobytes())

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for task in list(self._tasks):
            task.cancel()
        if self.turns:
            self.turns.close()
        if self.ear is not None:
            self.ear.stop()
        if self.connection is not None:
            try:
                await self.connection.disconnect()
            except Exception:  # noqa: BLE001
                LOGGER.debug("closing the staff connection failed", exc_info=True)

    async def _ended(self, _connection) -> None:
        if not self._closed and self._on_closed is not None:
            await self._on_closed()

    def _spawn(self, coro) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _receive(self) -> None:
        from aiortc.mediastreams import MediaStreamError

        track = self.connection.audio_input_track()
        if track is None:
            return
        while not self._closed:
            try:
                frame = await asyncio.wait_for(track.recv(), timeout=2.0)
            except TimeoutError:
                continue
            except MediaStreamError:
                return
            try:
                mono = [f.to_ndarray().reshape(-1) for f in self._to_mono.resample(frame)]
                if mono:
                    await self.feed_48k(np.concatenate(mono).astype(np.int16))
            except Exception:  # noqa: BLE001
                LOGGER.exception("staff audio frame of %s dropped", self.call.call_id)

    async def feed_48k(self, pcm48: np.ndarray) -> None:
        # staff's own voice goes to the customer untouched, at full level
        self._to_customer.push_overlay(np.asarray(pcm48, np.int16).tobytes(), 1.0)
        for event in await self.turns.feed(self._down.push(pcm48)):
            if isinstance(event, Commit):
                self._spawn(self._recognize(event))

    async def _recognize(self, commit: Commit) -> None:
        from .phonetics import extract_call_stt_context

        extra = {"context": extract_call_stt_context(self.call)} if getattr(self.engine.stt, "accepts_context", False) else {}
        result = await self.engine.stt.transcribe(commit.audio, call_id=f"{self.call.call_id}-staff",
                                                  final=True, **extra)
        text = result.text.strip()
        if text and not result.is_garbage and self.call.active:
            await self._on_text(text)
