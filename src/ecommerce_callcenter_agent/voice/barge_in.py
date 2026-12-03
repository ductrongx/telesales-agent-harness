"""Customer speech while the bot is talking: ignore, echo, backchannel or a real interruption (design §7.8).

Pure functions: the VAD and the STT partial go in, a class comes out. The pipeline acts on the
class (stop playing, keep going, wait); nothing here touches audio.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Literal

BargeClass = Literal["ignore", "pending", "echo", "backchannel", "interrupt"]

#: A single acknowledgement is not a turn: the customer is following along.
_ACKNOWLEDGEMENTS = frozenset({
    "dạ", "vâng", "ừ", "ừm", "ờ", "ơ", "à", "ồ", "ạ", "uh", "uhm", "um", "ok", "okay", "oke",
    "được", "rồi", "phải", "đúng", "ra", "thế", "vậy", "hiểu", "biết", "nhỉ", "nhé", "nha",
    "hử", "ừa", "ừ ừ", "ờ ờ", "dạ dạ", "vâng vâng",
})
_MAX_ACK_WORDS = 3
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_EXPLICIT_INTERRUPT = re.compile(
    r"^(?:(?:à|ờ|ừ|dạ|vâng)\s+)*(?:(?:anh|chị|em|mình|tôi)\s+)?"
    r"(?:khoan|dừng lại|chờ đã|đợi đã|không phải|đừng)\b"
)


def words(text: str) -> list[str]:
    """Lower-case words without punctuation, NFC-normalized."""
    text = unicodedata.normalize("NFC", text).casefold()
    return _PUNCT.sub(" ", text).split()


def is_backchannel(text: str) -> bool:
    tokens = words(text)
    return 0 < len(tokens) <= _MAX_ACK_WORDS and all(t in _ACKNOWLEDGEMENTS for t in tokens)


def is_explicit_interrupt(text: str) -> bool:
    """A spoken instruction to stop or correct the previous turn."""
    return bool(_EXPLICIT_INTERRUPT.match(" ".join(words(text))))


def is_echo(heard: str, recently_played: str, *, threshold: float = 0.7) -> bool:
    """Whether ``heard`` is mostly the bot's own recent speech coming back through the mic.

    True when most of its words appear, in order, inside the text just played. A short heard
    fragment needs every word to match.
    """
    spoken = words(recently_played)
    tokens = words(heard)
    if not tokens or not spoken:
        return False
    matched, position = 0, 0
    for token in tokens:
        try:
            position = spoken.index(token, position) + 1
            matched += 1
        except ValueError:
            continue
    need = len(tokens) if len(tokens) <= 3 else threshold * len(tokens)
    return matched >= need


def classify(partial: str, *, speech_ms: int, recently_played: str = "",
             min_speech_ms: int = 300, pending_ms: int = 800) -> BargeClass:
    """What the customer's speech during the bot's turn is.

    * under ``min_speech_ms`` of speech: noise, ``ignore``;
    * the words are the bot's own: ``echo``;
    * only an acknowledgement ("dạ", "vâng ạ"): ``backchannel`` -- the bot keeps talking;
    * any other words: ``interrupt``;
    * speech but no words yet: ``pending`` until ``pending_ms``, then ``interrupt``.
    """
    if speech_ms < min_speech_ms:
        return "ignore"
    if not words(partial):
        return "interrupt" if speech_ms >= pending_ms else "pending"
    if is_echo(partial, recently_played):
        return "echo"
    if is_backchannel(partial):
        return "backchannel"
    return "interrupt"


def split_heard(sentences: list[tuple[str, int]], position_ms: int) -> tuple[str, str]:
    """The text the customer heard and the text they did not, given how far playback got.

    ``sentences`` is the bot's turn as ``(text, duration_ms)``; ``position_ms`` is the playback
    position into the whole turn. A sentence cut in the middle is split at a word, in proportion
    to the time played, so "heard" never claims words that were not spoken.
    """
    heard: list[str] = []
    unheard: list[str] = []
    start = 0
    for text, duration in sentences:
        end = start + max(duration, 1)
        if position_ms >= end:
            heard.append(text)
        elif position_ms <= start:
            unheard.append(text)
        else:
            tokens = text.split()
            cut = int(len(tokens) * (position_ms - start) / (end - start))
            heard.append(" ".join(tokens[:cut]))
            unheard.append(" ".join(tokens[cut:]))
        start = end
    return " ".join(t for t in heard if t), " ".join(t for t in unheard if t)
