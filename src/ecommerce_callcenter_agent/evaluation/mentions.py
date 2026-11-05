"""Did this value actually surface in what the agent said or sent?

``facts_used`` is defined by the trace schema as a slot "used meaningfully in this turn (in
the dialogue or in a tool argument)". That is a question about surfaces, not about intent, so
it is answered here by matching rather than by judgement — which matters, because the alternative
is listing every recalled fact and claiming carry-over credit for values the agent never
mentioned.

Vietnamese price surfaces are the whole difficulty. ``1521000`` is said as "1.521.000đ", written
as "1521k", and spoken as "1 triệu 521". A strict string comparison misses all three and would
report no carry-over for a turn that carried everything over, so the matcher normalises the
text instead of hoping the agent formats numbers the way the database stores them.

The bias is deliberate and one-directional: this module would rather miss a mention than invent
one. A missed mention costs carry-over credit the run earned; an invented one claims credit it
did not.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

#: Digit runs, allowing the thousands separators Vietnamese text actually uses.
_NUMBER = re.compile(r"\d[\d.,\s]*")

#: Magnitude suffixes, longest first so "trieu" is tried before "tr".
_SUFFIXES: tuple[tuple[str, int], ...] = (
    ("trieu", 1_000_000),
    ("tr", 1_000_000),
    ("k", 1_000),
)


def fold(text: str) -> str:
    """Case-folded, compatibility-normalised text.

    NFKD rather than NFD so that "m²" folds to something containing "m2": the superscript is a
    compatibility character, and a canonical-only normalisation leaves it standing.
    """
    return unicodedata.normalize("NFKD", text).casefold()


def numbers_in(text: str) -> set[int]:
    """Every integer the text could be stating, including abbreviated magnitudes.

    A run like ``1.521.000`` yields 1521000; ``1521k`` yields both 1521000 and 1521, because
    the bare digits may themselves be the value and deciding which was meant is not this
    module's job — reporting both keeps a true match from being missed.
    """
    folded = fold(text)
    found: set[int] = set()
    for match in _NUMBER.finditer(folded):
        digits = re.sub(r"[.,\s]", "", match.group())
        if not digits:
            continue
        value = int(digits)
        found.add(value)
        tail = folded[match.end():match.end() + 6].lstrip()
        for suffix, factor in _SUFFIXES:
            if tail.startswith(suffix):
                found.add(value * factor)
                break
    return found


def mentions(value: Any, text: str) -> bool:
    """Whether ``value`` surfaces in ``text``.

    Booleans return ``False``. A boolean has no surface form of its own — "có trẻ nhỏ" states
    ``has_children`` without the word "true" appearing — so claiming a match would be guessing,
    and claiming every boolean matched would credit carry-over for any turn at all.
    """
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value in numbers_in(text)
    if isinstance(value, str):
        needle = fold(value).strip()
        return bool(needle) and needle in fold(text)
    if isinstance(value, dict):
        # An object surfaces through its parts: a delivery area is said as "Cầu Giấy", never
        # as its JSON. One part is enough, because "giao Cầu Giấy như lần trước" is the
        # carry-over the metric is asking about.
        return any(mentions(item, text) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(mentions(item, text) for item in value)
    return False


def mentioned_anywhere(value: Any, surfaces: Iterable[str]) -> bool:
    return any(mentions(value, surface) for surface in surfaces if surface)


def tool_surfaces(tool_calls: Iterable[dict]) -> list[str]:
    """Argument values as text, so a fact passed to a tool counts as used.

    Only values, not argument names. The grader credits argument *names* separately and none
    of the carry-over slots matches one on this tool set, so including names here would mix
    two different signals into one.
    """
    surfaces: list[str] = []
    for call in tool_calls:
        for item in (call.get("args") or {}).values():
            surfaces.extend(_flatten(item))
    return surfaces


def _flatten(value: Any) -> list[str]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, str)):
        return [str(value)]
    if isinstance(value, dict):
        return [part for item in value.values() for part in _flatten(item)]
    if isinstance(value, (list, tuple)):
        return [part for item in value for part in _flatten(item)]
    return []
