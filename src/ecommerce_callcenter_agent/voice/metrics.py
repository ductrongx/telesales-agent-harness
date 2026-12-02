"""Per-turn timing marks for TTFA (design §9.3).

The BTC rule (evals/huong-dan-do-latency.md): TTFA runs from the end of the customer's speech to
the first audio byte leaving the server. Marks are taken on one monotonic clock; ``speech_end``
is the start of the measurement, so every other mark is reported as milliseconds after it.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

MARKS = ("speech_end", "turn_commit", "stt_final", "first_sentence", "tts_first_chunk", "first_audio")


@dataclass
class TurnClock:
    """Marks of one customer turn. ``clock`` returns seconds and is injectable for tests."""

    clock: Callable[[], float] = time.perf_counter
    marks: dict[str, float] = field(default_factory=dict)
    first_sentence_kind: str | None = None
    first_content_at: float | None = None
    extra: dict = field(default_factory=dict)

    def mark(self, name: str, *, at: float | None = None) -> float:
        """Record ``name`` once (the first call wins) and return its time."""
        if name not in MARKS:
            raise ValueError(f"unknown mark {name!r}")
        self.marks.setdefault(name, self.clock() if at is None else at)
        return self.marks[name]

    def sentence(self, kind: str, *, at: float | None = None) -> None:
        """Note that an agent sentence reached TTS; the first one sets ``first_sentence_kind``."""
        if self.first_sentence_kind is None:
            self.first_sentence_kind = kind
            self.mark("first_sentence", at=at)

    def audio_started(self, kind: str) -> None:
        """The first byte of a sentence's audio left the server.

        The first such call is TTFA; the first one for a ``content`` sentence (not a filler) is
        TTFA-content, which is what the customer actually waits for.
        """
        self.mark("first_audio")
        if kind == "content" and self.first_content_at is None:
            self.first_content_at = self.clock()

    def _ms(self, name: str) -> int | None:
        start = self.marks.get("speech_end")
        end = self.marks.get(name)
        return None if start is None or end is None else round((end - start) * 1000)

    @property
    def ttfa_ms(self) -> int | None:
        return self._ms("first_audio")

    @property
    def ttfa_content_ms(self) -> int | None:
        """Until the first audio of a sentence that carries information (not a filler)."""
        start = self.marks.get("speech_end")
        if start is None or self.first_content_at is None:
            return None
        return round((self.first_content_at - start) * 1000)

    def to_trace(self) -> dict:
        """The ``latency`` block of a voice trace row."""
        return {
            "ttfa_ms": self.ttfa_ms,
            "ttfa_content_ms": self.ttfa_content_ms,
            "voice": {
                "speech_end_ms": 0 if "speech_end" in self.marks else None,
                "turn_commit_ms": self._ms("turn_commit"),
                "stt_final_ms": self._ms("stt_final"),
                "harness_first_sentence_ms": self._ms("first_sentence"),
                "first_sentence_kind": self.first_sentence_kind,
                "tts_first_chunk_ms": self._ms("tts_first_chunk"),
                "first_audio_sent_ms": self._ms("first_audio"),
                **self.extra,
            },
        }
