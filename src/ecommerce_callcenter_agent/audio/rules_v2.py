"""Conservative, reference-independent lexical repairs for Vietnamese recordings."""
from __future__ import annotations

import re

_PHONE_WORDS = {
    "zero": "không", "oh": "không", "one": "một", "two": "hai",
    "three": "ba", "four": "bốn", "five": "năm", "six": "sáu",
    "seven": "bảy", "eight": "tám", "nine": "chín",
    "linh": "không", "lẻ": "không",
}
_PHONE_TOKEN = r"(?:không|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|linh|lẻ|zero|oh|one|two|three|four|five|six|seven|eight|nine|[0-9])"
_PHONE = re.compile(
    r"(?<!\w)(?P<cue>số\s+điện\s+thoại|điện\s+thoại|sđt|phone\s+number|zalo)"
    r"(?P<sep>\s*(?:là\s*|:\s*)?)"
    r"(?P<digits>" + _PHONE_TOKEN + r"(?:[\s.\-]+" + _PHONE_TOKEN + r"){8,10})(?!\w)", re.I)
_VI_DIGITS = {"không": "0", "một": "1", "hai": "2", "ba": "3", "bốn": "4",
              "năm": "5", "sáu": "6", "bảy": "7", "tám": "8", "chín": "9"}
_MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
           "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
           "november": 11, "december": 12}
_CODE = re.compile(r"(?<!\w)(?:order\s+(?:id|code)|mã\s+đơn\s+hàng)\s*[:#]?\s*([A-Z]{1,5}[\s-]?[0-9]{3,})(?!\w)", re.I)
_SKU = re.compile(r"(?<!\w)SKU\s*[:#-]?\s*([A-Z]{2})[\s-]+([A-Z0-9]{1,8})(?!\w)", re.I)
_ENGLISH_DATE = re.compile(
    r"(?<!\w)(?P<cue>ngày|hẹn|giao\s+ngày)\s+(?P<day>[0-9]{1,2})\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)(?!\w)", re.I)


def repair_lexical_v2(text: str) -> str:
    """Repair only explicit phone, order-code and calendar contexts.

    Preserve raw model output elsewhere, including ambiguous isolated numbers.
    """
    def phone(match: re.Match[str]) -> str:
        tokens = re.findall(r"\w+", match["digits"].lower())
        mapped = [_VI_DIGITS.get(_PHONE_WORDS.get(token, token)) for token in tokens]
        if len(mapped) != 10 or any(digit is None for digit in mapped) or mapped[0] != "0":
            return match[0]
        cue = "số điện thoại" if match["cue"].lower() == "phone number" else match["cue"]
        # Keep the spoken form so the existing PII guard can tokenize it.
        return cue + match["sep"] + " ".join(_PHONE_WORDS.get(token, token) for token in tokens)

    text = _PHONE.sub(phone, text)
    text = _CODE.sub(lambda match: "mã đơn hàng " + re.sub(r"\s+", "", match[1]).upper(), text)
    text = _SKU.sub(lambda match: f"SKU-{match[1].upper()}-{match[2].upper()}", text)
    return _ENGLISH_DATE.sub(
        lambda match: (f"{match['cue']} " if match['cue'].lower() != 'hẹn' else "hẹn ngày ")
        + f"{match['day']} tháng {_MONTHS[match['month'].lower()]}", text)


def format_normalized_money_v2(text: str) -> str:
    """Render already resolved VND amounts without changing their numeric value."""
    return re.sub(
        r"(?<![\w.])([0-9]+)\s+đồng\b",
        lambda match: f"{int(match[1]):,}".replace(",", ".") + "đ",
        text,
        flags=re.I,
    )
