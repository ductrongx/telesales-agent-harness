"""Restore Vietnamese accents in unaccented chat text with a syllable language model.

Most chat is typed without accents ("c goi lai may loc khong khi"). A word list can only fix the
words somebody thought of; this picks, for every unaccented syllable, the accented spelling that
best fits its neighbours, using counts of syllables and syllable pairs taken from the shop's own
documents (``scripts/dev/build_accent_lm.py``). A syllable the model has never seen stays as typed,
a syllable that already carries a mark is never changed, and the source message is untouched --
the result only feeds the canonical text the later stages read.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

_MODEL = Path(__file__).with_name("data") / "accent_lm.json.gz"
_WORD = re.compile(r"(?<![\w-])[^\W\d_]+(?![\w-])")
_MARKED = re.compile(r"[ăâêôơưđàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]")
#: Weight of the pair statistics against the single-syllable ones.
_PAIR = 0.8
_UNSEEN = 0.5


def fold(text: str) -> str:
    """Lower-case and strip every mark: the form accent-insensitive matching should compare on."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.replace("đ", "d")


class _Model:
    def __init__(self, uni: dict[str, int], bi: dict[str, int], pronouns: list[str]):
        self.uni = uni
        self.total = sum(uni.values()) or 1
        self.bi = {}
        for key, count in bi.items():
            prev, _, word = key.partition("|")
            self.bi[(prev, word)] = count
        self.variants: dict[str, list[str]] = {}
        for word in uni:
            self.variants.setdefault(fold(word), []).append(word)
        # Words that fill the same slot in a sentence share what is known about the slot: "báo chị"
        # and "báo anh" are both an address term after a verb, however often each was seen.
        self.pronouns = set(pronouns)
        mass = sum(uni.get(word, 0) for word in self.pronouns) or 1
        self.share = {word: uni.get(word, 0) / mass for word in self.pronouns}

    def _rate(self, prev: str, word: str) -> float:
        """How often ``word`` follows ``prev``, from the word pair or from the pronoun slot."""
        before = self.uni.get(prev, 0) if prev != "<s>" else 1
        pair = self.bi.get((prev, word), 0)
        rate = pair / max(before, pair) if before and pair else 0.0
        if word in self.pronouns:
            slot_before = before
            slot = self.bi.get((prev, PRONOUN), 0)
            if slot_before and slot:
                rate = max(rate, slot / max(slot_before, slot) * self.share.get(word, 0.0))
        if prev in self.pronouns:
            slot_before = self.uni.get(PRONOUN, 0)
            slot = self.bi.get((PRONOUN, word), 0)
            if slot_before and slot:
                rate = max(rate, slot / max(slot_before, slot))
        return rate

    def score(self, prev: str, word: str) -> float:
        single = (self.uni.get(word, 0) + _UNSEEN) / (self.total + _UNSEEN * len(self.uni))
        rate = self._rate(prev, word)
        if rate:
            return math.log(_PAIR * rate + (1 - _PAIR) * single)
        return math.log((1 - _PAIR) * single)


PRONOUN = "<P>"
_PLACES = Path(__file__).with_name("data") / "places.txt"


@lru_cache(maxsize=1)
def _model() -> _Model | None:
    try:
        with gzip.open(_MODEL, "rt", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError:
        return None
    return _Model(data["uni"], data["bi"], data.get("pronouns") or [])


@lru_cache(maxsize=1)
def _places() -> dict[tuple[str, ...], tuple[str, ...]]:
    """Place names by their accent-folded syllables; matched whole, before any scoring."""
    try:
        lines = _PLACES.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        name = unicodedata.normalize("NFC", line.strip())
        if name and not name.startswith("#"):
            syllables = tuple(name.lower().split())
            found[tuple(fold(s) for s in syllables)] = syllables
    return found


def _candidates(model: _Model, word: str, accented_typist: bool = False) -> list[str]:
    lower = word.lower()
    if len(lower) < 2 or _MARKED.search(lower) or not (word.islower() or word.istitle()):
        return [lower]
    found = model.variants.get(lower)
    if not found:
        return [lower]
    if accented_typist:
        # Someone who types accents leaves a syllable bare because it has none ("gia hạn", "con",
        # "hen suyễn"): do not turn it into a commoner word ("giá", "còn", "hẹn"), even one the
        # model has never seen bare.
        return [lower]
    return found if lower in found else [*found, lower]


def _fixed_names(words: list[str], starts: list[bool]) -> dict[int, str]:
    """Place names recognised as whole names, and capitalised words that are some other name.

    A capitalised word in the middle of a sentence is a name (a person, a street, a ward). Its
    accents cannot be inferred from how ordinary words follow each other, and a wrong guess
    would damage what the address extractor reads, so it is left as typed.
    """
    places, fixed, index = _places(), {}, 0
    while index < len(words):
        for size in (4, 3, 2, 1):
            chunk = words[index:index + size]
            if len(chunk) < size:
                continue
            match = places.get(tuple(fold(w) for w in chunk))
            if match and (size > 1 or chunk[0].istitle()):
                fixed.update({index + i: syllable for i, syllable in enumerate(match)})
                index += size
                break
        else:
            if words[index].istitle() and not starts[index]:
                fixed[index] = words[index].lower()
            index += 1
    return fixed


def types_accents(text: str) -> bool:
    """Whether the writer of ``text`` uses a Vietnamese keyboard (most syllables carry a mark)."""
    return _types_accents(_WORD.findall(text or ""))


def _types_accents(words: list[str]) -> bool:
    """Most of the message's syllables already carry a mark: the writer uses a Vietnamese keyboard."""
    long = [w for w in words if len(w) > 1]
    return bool(long) and sum(bool(_MARKED.search(w.lower())) for w in long) / len(long) >= 0.3


def _decode(model: _Model, words: list[str], fixed: dict[int, str], typist: bool) -> list[str]:
    options = [[fixed[i]] if i in fixed else _candidates(model, word, typist)
               for i, word in enumerate(words)]
    if all(len(choice) == 1 for choice in options):
        return [choice[0] for choice in options]
    best = {"<s>": (0.0, [])}
    for choice in options:
        step = {}
        for word in choice:
            step[word] = max(
                ((score + model.score(prev, word), path + [word]) for prev, (score, path) in best.items()),
                key=lambda item: item[0],
            )
        best = step
    return max(best.values(), key=lambda item: item[0])[1]


def _shaped(original: str, restored: str) -> str:
    if original.istitle() and not original.isupper():
        return restored[:1].upper() + restored[1:]
    return restored


def restore(text: str, typed: str | None = None) -> str:
    """Return ``text`` with accents restored on the unaccented syllables the model recognises.

    ``typed`` is what the customer actually typed, when ``text`` is that after other rewriting
    (shorthand that expands to accented words says nothing about how they type).
    """
    model = _model()
    if model is None:
        return text
    pieces = list(_WORD.finditer(text))
    if not pieces:
        return text
    words = [match.group() for match in pieces]
    starts = [not text[:match.start()].rstrip() or text[:match.start()].rstrip()[-1] in ".!?\n"
              for match in pieces]
    typist = _types_accents([m.group() for m in _WORD.finditer(typed)] if typed is not None else words)
    chosen = _decode(model, words, _fixed_names([w for w in words], starts), typist)
    out, cursor = [], 0
    for match, original, word in zip(pieces, words, chosen):
        out.append(text[cursor:match.start()])
        out.append(_shaped(original, word) if word != original.lower() else original)
        cursor = match.end()
    out.append(text[cursor:])
    return "".join(out)
