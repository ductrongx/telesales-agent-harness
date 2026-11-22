"""System audio ITN and separate PII-safe projections; never reference-derived."""
import re
import unicodedata

from ecommerce_callcenter_agent.guardrails.pii import PIIVault, safe_text
from ecommerce_callcenter_agent.perception.numbers import (
    normalize_money, normalize_sizes, normalize_spoken_codes,
)
from ecommerce_callcenter_agent.perception.audio_dates import normalize_audio_dates

_WORD_DIGITS = {"không": "0", "zero": "0", "oh": "0", "o": "0", "một": "1",
                "hai": "2", "ba": "3", "bốn": "4", "bon": "4", "năm": "5",
                "nam": "5", "sáu": "6", "sau": "6", "bảy": "7", "bay": "7",
                "tám": "8", "tam": "8", "chín": "9", "chin": "9"}
_DIGIT = r"(?:" + "|".join(_WORD_DIGITS) + r"|[0-9]+)(?!\w)"
_SEQUENCE = r"(?:\+84[\s.-]*|0084[\s.-]*)?" + _DIGIT + r"(?:[\s,.-]+" + _DIGIT + r")*"
_PHONE_CUE = re.compile(
    r"(?<!\w)(?:số\s+điện\s+thoại|điện\s+thoại|sđt|zalo)"
    r"\s*(?:(?:của\s+(?:tôi|chị|anh|em)|là|:)[\s:]*)*"
    r"(?P<digits>" + _SEQUENCE + r")", re.I,
)
_LONG_SEQUENCE = re.compile(r"(?<!\w)" + _SEQUENCE, re.I)


def _phone_digits(raw: str) -> str | None:
    words = re.findall(r"\w+", raw.lower())
    digits = "".join(_WORD_DIGITS.get(word, word) for word in words)
    if raw.lstrip().startswith("+84"):
        digits = "0" + digits[2:]
    elif digits.startswith("0084"):
        digits = "0" + digits[4:]
    return digits if re.fullmatch(r"0[0-9]{9,10}", digits) else None


def _phone_token(raw: str, vault: PIIVault) -> str:
    digits = _phone_digits(raw)
    if digits is not None:
        token = vault.token(digits, "PHONE")
        vault.alias(token, raw, "PHONE")
        return token
    return vault.token(raw, "PRIVATE")


def protect_audio_text(text: str, vault: PIIVault) -> str:
    """Keep raw lexical evidence while hiding recognized spoken/digit identifiers."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonblank recording text")
    text = unicodedata.normalize("NFC", text)

    def explicit_phone(match: re.Match) -> str:
        begin, end = match.span("digits")
        raw = text[begin:end]
        words = re.findall(r"\w+", raw)
        if len(words) == 1 and not words[0].isdigit():
            # "kết nối điện thoại không em?": one spoken digit word is the question "không",
            # not a zero. Tokenised, every later "không" in the call became [[PRIVATE_n]].
            # Two or more ("SĐT không chín tám") are a number, if incomplete, and stay hidden.
            return match[0]
        return match[0][:begin - match.start()] + _phone_token(raw, vault)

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
    safe_text(source)
    return source


def postprocess_audio_text(text: str, call_date: str | None = None) -> str:
    """Trusted-local numeric ITN; incomplete numbers are never repaired or exposed."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonblank recording text")
    text = unicodedata.normalize("NFC", text)

    def explicit_phone(match: re.Match) -> str:
        begin, end = match.span("digits")
        raw = match.string[begin:end]
        return match[0][:begin - match.start()] + (_phone_digits(raw) or raw)

    text = _PHONE_CUE.sub(explicit_phone, text)
    text = _LONG_SEQUENCE.sub(lambda m: _phone_digits(m[0]) or m[0], text)
    text = normalize_spoken_codes(text)
    text = normalize_money(text)
    text = normalize_sizes(text)
    text = normalize_audio_dates(text, call_date)
    return re.sub(r"\s+", " ", text).strip()


def prepare_audio_text(text: str, vault: PIIVault, call_date: str) -> tuple[str, str]:
    """The protected transcript as heard, and its canonical form for the rules.

    Canonical = product names corrected (the same step a recording gets after ASR, so a
    hotline transcript that arrives as text is read the same way), then numeric ITN.
    The correction is idempotent, so a recording already corrected is unchanged.
    """
    from ecommerce_callcenter_agent.audio.corrections import correct_asr_terms

    source = protect_audio_text(text, vault)
    canonical = postprocess_audio_text(correct_asr_terms(source), call_date)
    safe_text(canonical)
    return source, canonical
