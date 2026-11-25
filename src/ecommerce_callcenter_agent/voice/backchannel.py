"""The bot's "dạ" while the customer talks at length (design §7.9).

A person on the phone says "dạ"/"vâng" now and then so the speaker knows they are heard. The bot does the
same when the customer has talked for several seconds and pauses briefly with Smart Turn saying they are not
done. The sound goes on its own mixing channel, quieter than speech: it never becomes an agent turn, never
enters the conversation history and never reaches the customer's transcript.

This module only decides *whether and which word*; the cue comes from ``TurnManager`` (``Cue``) and the
audio is mixed by the pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class BackchannelPolicy:
    min_gap_ms: int = 5000
    words: tuple[str, ...] = ("Dạ", "Vâng")
    _last_at_ms: int | None = field(default=None, init=False)
    _last_word: str | None = field(default=None, init=False)
    _count: int = field(default=0, init=False)

    def choose(self, now_ms: int) -> str | None:
        """The word to say now, or ``None`` when one was said less than ``min_gap_ms`` ago."""
        if self._last_at_ms is not None and now_ms - self._last_at_ms < self.min_gap_ms:
            return None
        options = [w for w in self.words if w != self._last_word] or list(self.words)
        word = options[self._count % len(options)]
        self._last_at_ms, self._last_word = now_ms, word
        self._count += 1
        return word
