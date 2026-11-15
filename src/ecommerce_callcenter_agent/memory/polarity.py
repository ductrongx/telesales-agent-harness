"""Whether a mentioned value is being chosen, rejected, or merely asked about.

Perception returns the values it heard, and capture used to treat every one of them as
a choice. So "khong lay mau den nua, cho anh mau trang di em" produced two colour
candidates -- one for the colour the customer wanted and one for the colour they had
just refused -- and the refused one won on list order. Mem0 then stored and retrieved
that, accurately, forever.

Three readings have to be told apart, because they lead to different writes:

``ASSERT``
    The value is the customer's current choice. It may become the active fact.
``RETRACT``
    The value is being rejected. It is real history and belongs in the episode, but it
    must never become the active fact, and it must not be turned into a choice of
    something else either -- "khong lay mau den nua" says what the customer does not
    want and nothing about what they do.
``INQUIRE``
    The value is the subject of a question. "Co mau trang khong?" is a request for
    information; answering it is not the customer deciding anything.

Judged on the entity's own evidence slice rather than the whole turn, which is the
point of the design. A turn-level scan for "khong" cannot tell which phrase the
negation governs, and in a sentence that rejects one colour and chooses another it
would mark both -- or neither. The evidence slice is the span perception attached to
*that* value, so the negation it contains is the negation that applies to it.

Heuristics, and deliberately conservative where they are unsure: ``ASSERT`` is the
default because it is the reading that existing behaviour already depends on, and the
write path has its own confirmation gate behind this. What matters is that a clear
rejection is never read as a choice.
"""
from __future__ import annotations

import re
import unicodedata

#: The value is the customer's current choice.
ASSERT = "assert"
#: The value is rejected and must not become the active fact.
RETRACT = "retract"
#: The value is being asked about, not chosen.
INQUIRE = "inquire"

_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def normalise(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace. Matching only, never storage."""
    folded = unicodedata.normalize("NFD", (text or "").translate(_DSTROKE))
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(stripped.lower().split())

#: Rejection markers. "thoi" and "doi y" carry it on their own; the rest need a
#: negator, which keeps "lay mau trang" from reading as a refusal.
_NEGATOR = r"(?:khong|ko|chang|chua|dung|mien|bo)"

#: A rejection of this value. ``nua`` and ``thay vi`` are the strongest signals in
#: Vietnamese: both mark a value being dropped in favour of something else.
_RETRACT = re.compile(
    rf"\b{_NEGATOR}\s+(?:\S+\s+){{0,3}}?\S*\s*nua\b"
    rf"|\b{_NEGATOR}\s+(?:muon|lay|can|thich|chon|dat|mua)\b"
    rf"|\bthoi\s+{_NEGATOR}\b"
    rf"|\bbo\s+(?:qua\s+)?(?:mau|size|mon|cai)\b"
    rf"|\bthay\s+vi\b"
    rf"|\b{_NEGATOR}\s+phai\b",
)

#: A question about this value rather than a decision on it. Vietnamese marks yes/no
#: questions with a trailing particle, so the trailing "khong" is the reliable signal
#: and must not be read as a negation.
_INQUIRE = re.compile(
    r"\bco\s+(?:\S+\s+){0,6}?khong\b"
    r"|\bkhong\s*(?:a|ta|the|v|vay|nhi|em|anh|chi)?\s*[?]"
    r"|[?]\s*$"
    r"|\bcon\s+(?:\S+\s+){0,4}?khong\b"
    r"|\bbao\s+nhieu\b|\bthe\s+nao\b|\bnhu\s+the\s+nao\b",
)


def polarity_for(source_text: str | None) -> str:
    """How this value was meant, from the span perception quoted for it.

    A question is checked first. "Co mau trang khong?" contains "khong", and reading
    that as a rejection would be worse than reading it as a choice: it invents a
    refusal the customer never made.
    """
    flat = normalise(source_text or "")
    if not flat:
        return ASSERT
    if _INQUIRE.search(flat):
        return INQUIRE
    if _RETRACT.search(flat):
        return RETRACT
    return ASSERT


def is_choice(polarity: str) -> bool:
    """Whether a value with this polarity may become the customer's active fact."""
    return polarity == ASSERT
