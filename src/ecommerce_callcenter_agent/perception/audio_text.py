"""Prepare ASR text locally; preserve evidence and mask spoken identifiers first."""
from datetime import date, timedelta
import re
import unicodedata

from ecommerce_callcenter_agent.guardrails.pii import PIIVault, safe_text
from ecommerce_callcenter_agent.perception.numbers import normalize_money

_WORD_DIGITS = {"không": "0", "zero": "0", "oh": "0", "o": "0", "một": "1",
                "hai": "2", "ba": "3", "bốn": "4", "bon": "4", "năm": "5",
                "nam": "5", "sáu": "6", "sau": "6", "bảy": "7", "bay": "7",
                "tám": "8", "tam": "8", "chín": "9", "chin": "9"}
_DIGIT = r"(?:" + "|".join(_WORD_DIGITS) + r"|[0-9]+)(?!\w)"
_SEQUENCE = _DIGIT + r"(?:[\s,.-]+" + _DIGIT + r")*"
_PHONE_CUE = re.compile(
    r"(?<!\w)(?:số\s+điện\s+thoại|điện\s+thoại|sđt|zalo)"
    r"\s*(?:(?:của\s+(?:tôi|chị|anh|em)|là|:)[\s:]*)*"
    r"(?P<digits>" + _SEQUENCE + r")", re.I,
)
_LONG_SEQUENCE = re.compile(r"(?<!\w)" + _SEQUENCE, re.I)
_RELATIVE_DATE = re.compile(r"(?<!\w)(ngày\s+mai|mai|ngày\s+kia)(?!\w)", re.I)


def _phone_token(raw: str, vault: PIIVault) -> str:
    words = re.findall(r"\w+", raw.lower())
    digits = "".join(_WORD_DIGITS.get(word, word) for word in words)
    # Local Vietnamese phone canonicalization; incomplete numbers stay private,
    # never promoted to a valid phone entity or repaired using a reference/CRM.
    if re.fullmatch(r"0[0-9]{9,10}", digits):
        token = vault.token(digits, "PHONE")
        vault.alias(token, raw, "PHONE")
        return token
    return vault.token(raw, "PRIVATE")


def prepare_audio_text(text: str, vault: PIIVault, call_date: str) -> tuple[str, str]:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonblank recording text")
    business_date = date.fromisoformat(call_date)
    text = unicodedata.normalize("NFC", text)

    def explicit_phone(match: re.Match) -> str:
        begin, end = match.span("digits")
        return match[0][:begin - match.start()] + _phone_token(text[begin:end], vault)

    text = _PHONE_CUE.sub(explicit_phone, text)

    def long_sequence(match: re.Match) -> str:
        raw = match[0]
        words = re.findall(r"\w+", raw)
        digits = "".join(_WORD_DIGITS.get(word.lower(), word) for word in words)
        # Do not mistake a large numeric price for a phone without a phone cue.
        spoken = any(not word.isdigit() for word in words)
        if (len(digits) >= 9 and digits.isascii() and digits.isdigit()
                and (spoken or digits.startswith("0"))):
            return _phone_token(raw, vault)
        return raw

    text = _LONG_SEQUENCE.sub(long_sequence, text)
    source = vault.redact(text)
    canonical = normalize_money(source)

    def relative_date(match: re.Match) -> str:
        days = 2 if "kia" in match[0].lower() else 1
        return (business_date + timedelta(days=days)).isoformat()

    canonical = _RELATIVE_DATE.sub(relative_date, canonical)
    canonical = re.sub(r"\s+", " ", canonical).strip()
    safe_text(source)
    safe_text(canonical)
    return source, canonical
