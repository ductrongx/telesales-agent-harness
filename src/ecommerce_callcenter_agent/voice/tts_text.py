"""Written Vietnamese → what a TTS voice should say (VOICE_REALTIME_DESIGN.md §7.7).

The agent keeps numbers as digits because the guards compare them with tool data; this runs
*after* the guards and only changes how a sentence is read, never what it says:
``4.890.000đ`` → "bốn triệu tám trăm chín mươi nghìn đồng", ``0982 123 456`` → digits in
groups with a pause between them, ``12/03`` → "ngày mười hai tháng ba", ``25m²`` → "hai mươi
lăm mét vuông". Deterministic and dependency free, so a wrong reading is a unit-test failure,
not a model's mood.
"""
from __future__ import annotations

import re
from typing import Callable

_DIGITS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_GROUPS = ("", "nghìn", "triệu", "tỷ")
_LETTERS = {
    "a": "a", "b": "bê", "c": "xê", "d": "đê", "e": "e", "f": "ép", "g": "giê", "h": "hát",
    "i": "i", "j": "gi", "k": "ca", "l": "e lờ", "m": "em mờ", "n": "en nờ", "o": "ô",
    "p": "pê", "q": "quy", "r": "e rờ", "s": "ét", "t": "tê", "u": "u", "v": "vê",
    "w": "vê kép", "x": "ích", "y": "i dài", "z": "dét",
}
_ABBREVIATIONS = (
    (re.compile(r"\bCOD\b"), "thanh toán khi nhận hàng"),
    (re.compile(r"\b(?:SĐT|SDT|sđt|sdt)\b"), "số điện thoại"),
    (re.compile(r"\bCCCD\b"), "căn cước công dân"),
    (re.compile(r"\bVAT\b"), "vê a tê"),
)
_WORD = r"[\wÀ-ỹ]"


def number_words(value: int) -> str:
    """A non-negative integer in words: 15 → "mười lăm", 2026 → "hai nghìn không trăm hai mươi sáu"."""
    if value < 0:
        return "âm " + number_words(-value)
    if value == 0:
        return _DIGITS[0]
    groups = []
    while value:
        value, group = divmod(value, 1000)
        groups.append(group)
    if len(groups) > len(_GROUPS) * 2:
        return " ".join(_DIGITS[int(c)] for c in str(value))
    words: list[str] = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        # After a larger group, a group under 100 is read with its zero hundreds: "không trăm lẻ năm".
        words.append(_under_thousand(group, full=bool(words) and group < 100))
        unit = _GROUPS[index % len(_GROUPS)]
        if index >= len(_GROUPS):
            unit = (unit + " " if unit else "") + "tỷ"
        if unit:
            words.append(unit)
    return " ".join(words)


def _under_thousand(value: int, *, full: bool = False) -> str:
    hundreds, rest = divmod(value, 100)
    words: list[str] = []
    if hundreds:
        words += [_DIGITS[hundreds], "trăm"]
    elif full:
        words += [_DIGITS[0], "trăm"]
    if rest:
        tens, ones = divmod(rest, 10)
        if tens == 0:
            if hundreds or full:
                words.append("lẻ")
            words.append(_DIGITS[ones])
        elif tens == 1:
            words.append("mười")
            if ones:
                words.append("lăm" if ones == 5 else _DIGITS[ones])
        else:
            words += [_DIGITS[tens], "mươi"]
            if ones:
                words.append("mốt" if ones == 1 else "lăm" if ones == 5 else _DIGITS[ones])
    return " ".join(words)


def _digit_run(digits: str) -> str:
    return " ".join(_DIGITS[int(c)] for c in digits)


def _plain_number(raw: str) -> str:
    """``4.890.000`` / ``25`` / ``4,5`` / ``007`` as a reader would say it."""
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
        return number_words(int(re.sub(r"[.,]", "", raw)))
    if re.fullmatch(r"\d+[.,]\d+", raw):
        left, right = re.split(r"[.,]", raw)
        return number_words(int(left)) + " phẩy " + _digit_run(right)
    if len(raw) > 1 and raw.startswith("0"):
        return _digit_run(raw)
    return number_words(int(raw))


def _spell(token: str) -> str:
    """A code read character by character, groups separated by a pause: ``DH12345``."""
    parts = re.findall(r"[A-Za-z]+|\d+", token)
    return ", ".join(
        " ".join(_LETTERS[c.lower()] for c in part) if part.isalpha() else _digit_run(part)
        for part in parts)


# -- the rules, applied in this order -------------------------------------------------------

_PHONE = re.compile(r"(?<![\d.,+])(?:\+84|0084|0)(?:[\s.\-]?\d){8,10}(?!\d)")
_DATE = re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\d/])")
_CLOCK = re.compile(r"(?<![\d:])(\d{1,2})\s*:\s*(\d{2})(?![\d:])")
_HOUR = re.compile(r"(?<![\d.,])(\d{1,2})\s*h(?:\s*(\d{2}))?(?!" + _WORD + ")")
_MONEY = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(?:đồng|vnđ|vnd|₫|đ)(?!" + _WORD + ")", re.I)
_SCALED = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(k|nghìn|ngàn|tr|triệu|tỷ)(?!" + _WORD + ")")
_AREA = re.compile(r"(?<=\d)\s*(?:m²|m2|m\^2)(?!" + _WORD + ")")
_PERCENT = re.compile(r"(?<=\d)\s*%")
_UNITS = ((re.compile(r"(?<=\d)\s*kg(?!" + _WORD + ")"), " ki lô gam"),
          (re.compile(r"(?<=\d)\s*cm(?!" + _WORD + ")"), " xen ti mét"),
          (re.compile(r"(?<=\d)\s*mm(?!" + _WORD + ")"), " mi li mét"),
          (re.compile(r"(?<=\d)\s*km(?!" + _WORD + ")"), " ki lô mét"),
          (re.compile(r"(?<=\d)\s*(?:lít|l)(?!" + _WORD + ")"), " lít"))
_SIZE = re.compile(r"(?i:\b(size|cỡ)\s+)([A-Z]{1,4})\b(?!" + _WORD + ")")
_SKU = re.compile(r"\bSKU(?:-[A-Z0-9]+)+\b")
_CODE = re.compile(r"\b[A-Z]{1,5}-?\d{3,}(?:-\d+)*\b|\b[A-Z]{2,5}(?:-[A-Z0-9]+)+\b")
_PLAIN = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:[.,]\d{3})+|\d+[.,]\d+|\d+)(?![\d]|[.,]\d)")
_LIST_BULLET = re.compile(r"(?m)^\s*(?:[-•*]|\d+[.)])\s+")
_MARKUP = re.compile(r"[*_`#>~|]+")


def _phone(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group())
    if digits.startswith("0084"):
        digits = "0" + digits[4:]
    elif digits.startswith("84") and len(digits) in (11, 12):
        digits = "0" + digits[2:]
    if len(digits) == 10:
        sizes = (4, 3, 3)
    elif len(digits) == 11:
        sizes = (4, 4, 3)
    else:
        return match.group()
    out, start = [], 0
    for size in sizes:
        out.append(_digit_run(digits[start:start + size]))
        start += size
    return ", ".join(out)


def _date(match: re.Match) -> str:
    day, month, year = int(match[1]), int(match[2]), match[3]
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return match.group()
    spoken = f"ngày {number_words(day)} tháng {number_words(month)}"
    return spoken + (f" năm {number_words(int(year))}" if year else "")


def _clock(match: re.Match) -> str:
    hour, minute = int(match[1]), int(match[2])
    if hour > 24 or minute > 59:
        return match.group()
    return f"{number_words(hour)} giờ" + (f" {number_words(minute)}" if minute else "")


def _hour(match: re.Match) -> str:
    hour = int(match[1])
    minute = match[2]
    if hour > 24 or (minute and int(minute) > 59):
        return match.group()
    return f"{number_words(hour)} giờ" + (f" {number_words(int(minute))}" if minute and int(minute) else "")


def _money(match: re.Match) -> str:
    return _plain_number(match[1]) + " đồng"


def _scaled(match: re.Match) -> str:
    unit = {"k": "nghìn", "ngàn": "nghìn", "tr": "triệu"}.get(match[2], match[2])
    return _plain_number(match[1]) + " " + unit


def to_spoken(text: str, *, product_name: Callable[[str], str | None] | None = None) -> str:
    """The sentence as it should be read aloud.

    ``product_name`` maps a SKU to its name (the catalog); without it, or for an unknown SKU,
    the code is not read out letter by letter, since a customer cannot use it either.
    """
    s = text
    s = _LIST_BULLET.sub("", s)
    s = _MARKUP.sub("", s)
    s = _PHONE.sub(_phone, s)
    s = _DATE.sub(_date, s)
    s = _CLOCK.sub(_clock, s)
    s = _HOUR.sub(_hour, s)
    s = _MONEY.sub(_money, s)
    s = _SCALED.sub(_scaled, s)
    s = _AREA.sub(" mét vuông", s)
    s = _PERCENT.sub(" phần trăm", s)
    for pattern, spoken in _UNITS:
        s = pattern.sub(spoken, s)
    s = _SIZE.sub(lambda m: f"{m[1]} " + " ".join(_LETTERS[c.lower()] for c in m[2]), s)
    s = _SKU.sub(lambda m: (product_name(m.group()) if product_name else None) or "sản phẩm này", s)
    s = _CODE.sub(lambda m: _spell(m.group()), s)
    for pattern, spoken in _ABBREVIATIONS:
        s = pattern.sub(spoken, s)
    s = _PLAIN.sub(lambda m: _plain_number(m.group()), s)
    s = s.replace("&", " và ").replace("→", " ")
    s = re.sub(r"\s+[-–—]\s+", ", ", s)
    s = re.sub(r"[()\[\]{}]", ", ", s)
    s = re.sub(r"\s*\n+\s*", ". ", s)
    s = re.sub(r"([.!?:;,])\s*(?:\.\s*)+", r"\1 ", s)
    s = re.sub(r",\s*,+", ",", s)
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,")
