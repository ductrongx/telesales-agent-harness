"""Symmetric text normalization for ASR evaluation, independent of references."""
import re
import unicodedata

NORMALIZATION_POLICY = (
    "Normalize Unicode to NFC and lowercase, verbalize standalone numeric values as "
    "Vietnamese words (including digit-by-digit phone-like sequences), replace punctuation "
    "with spaces, and collapse whitespace. This is a deterministic spelling convention, "
    "not canonicalization of numeral pronunciation variants or spoken dialects."
)

_DIGIT_WORDS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_SMALL = ("", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ", "tỷ tỷ")


def _under_thousand(value: int, *, full: bool = False) -> str:
    hundreds, remainder = divmod(value, 100)
    words: list[str] = []
    if hundreds:
        words.extend((_DIGIT_WORDS[hundreds], "trăm"))
    elif full:
        words.extend((_DIGIT_WORDS[0], "trăm"))
    if remainder:
        tens, ones = divmod(remainder, 10)
        if tens == 0:
            if hundreds or full:
                words.append("lẻ")
            words.append(_DIGIT_WORDS[ones])
        elif tens == 1:
            words.append("mười")
            if ones:
                words.append("lăm" if ones == 5 else _DIGIT_WORDS[ones])
        else:
            words.extend((_DIGIT_WORDS[tens], "mươi"))
            if ones:
                words.append("mốt" if ones == 1 else "lăm" if ones == 5 else _DIGIT_WORDS[ones])
    return " ".join(words)


def _integer_words(value: int) -> str:
    if value == 0:
        return _DIGIT_WORDS[0]
    groups: list[int] = []
    while value:
        value, group = divmod(value, 1000)
        groups.append(group)
    if len(groups) > len(_SMALL):
        return " "  # Leave unsupported magnitudes untouched.
    result: list[str] = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        result.append(_under_thousand(group, full=bool(result) and group < 100))
        if _SMALL[index]:
            result.extend(_SMALL[index].split())
    return " ".join(result)


def _verbalize(raw: str) -> str:
    # Decimal separators are only recognized for a single separator; repeated
    # separators and conventional three-digit groups denote grouped integers.
    digits = raw
    if re.fullmatch(r"\d+[.,]\d+", raw):
        left, right = re.split(r"[.,]", raw)
        if len(right) != 3 or len(left) > 3:
            if len(left) > 1 and left.startswith("0"):
                return " ".join(_DIGIT_WORDS[int(char)] for char in raw if char.isdigit())
            integer = _integer_words(int(left))
            return f"{integer} phẩy " + " ".join(_DIGIT_WORDS[int(char)] for char in right)
    digits = re.sub(r"[.,]", "", digits)
    # Leading-zero sequences are spoken as individual digits, preserving every digit.
    if len(digits) > 1 and digits.startswith("0"):
        return " ".join(_DIGIT_WORDS[int(char)] for char in digits)
    return _integer_words(int(digits))


_NUMBER = re.compile(r"(?<![\w/-])\d+(?:[.,]\d+)*(?![\w/-])")


def normalize_asr_text(text: str) -> str:
    """Normalize evaluation text with the same fixed policy for GT and hypotheses."""
    text = unicodedata.normalize("NFC", text).lower()

    def replace(match: re.Match[str]) -> str:
        value = _verbalize(match.group())
        return value if value.strip() else match.group()

    text = _NUMBER.sub(replace, text)
    text = "".join(char if char.isalnum() or char.isspace() else " " for char in text)
    return re.sub(r"\s+", " ", text).strip()
