"""Deterministic Vietnamese money parsing; ambiguous missing units stay unchanged."""
from decimal import Decimal, InvalidOperation
import re

_DIGITS = {"không": 0, "một": 1, "mốt": 1, "hai": 2, "ba": 3, "bốn": 4,
           "tư": 4, "năm": 5, "lăm": 5, "sáu": 6, "bảy": 7, "tám": 8, "chín": 9}
_MAGNITUDES = {"tỷ": 1_000_000_000, "tỉ": 1_000_000_000,
               "triệu": 1_000_000, "nghìn": 1000, "ngàn": 1000}
_UNIT_ALIASES = {"trieu": "triệu", "nghin": "nghìn", "ngan": "ngàn", "dong": "đồng"}
_WORD = "|".join((*_DIGITS, "mười", "mươi", "trăm", "linh", "lẻ", *_MAGNITUDES))
_SPOKEN = re.compile(r"(?<!\w)((?:" + _WORD + r")(?:\s+(?:" + _WORD + r"))*)(?:\s*(đồng|k))?(?!\w)", re.I)
_NUMERIC = re.compile(r"(?<![\w.,-])([0-9]+(?:[.,][0-9]+)*)\s*(triệu|trieu|nghìn|nghin|ngàn|ngan|tỷ|tỉ|ty|tr|k|đồng|dong|vnđ|vnd|đ)(?![\w-])", re.I)
_MIXED = re.compile(
    r"(?<![\w.,])(?:[0-9]+(?:[.,][0-9]+)*\s*(?:tỷ|tỉ|triệu|nghìn|ngàn)\s+)+"
    r"[0-9]+(?:[.,][0-9]+)*\s*đồng(?!\w)", re.I,
)
_GROUPED_TAIL = re.compile(
    r"(?<![\w.,])([0-9]+(?:[.,][0-9]+)*)\s*(tỷ|tỉ|triệu|nghìn|ngàn)\s+"
    r"([0-9]{1,3}(?:[.,][0-9]{3})+)(?!\w|[.,][0-9])(?:\s*đồng(?!\w))?", re.I,
)


_COEFFICIENT_WORD = "|".join((*_DIGITS, "mười", "mươi", "trăm", "linh", "lẻ"))
_AND_A_HALF = re.compile(
    r"(?<![\w.,])([0-9]+(?:[.,][0-9]+)?|(?:" + _COEFFICIENT_WORD + r")(?:\s+(?:"
    + _COEFFICIENT_WORD + r"))*)\s*(tỷ|tỉ|triệu|nghìn|ngàn)\s+rưỡi(?!\w)", re.I)


def _under_hundred(words: list[str], *, shorthand: bool = False) -> int | None:
    if len(words) == 1:
        return 10 if words[0] == "mười" else _DIGITS.get(words[0])
    if len(words) == 2:
        if words[0] == "mười" and words[1] in _DIGITS:
            return 10 + _DIGITS[words[1]]
        if words[0] in _DIGITS and _DIGITS[words[0]] >= 2 and words[1] == "mươi":
            return _DIGITS[words[0]] * 10
        # “hai trăm bốn chín k”: shorthand is accepted only after an explicit hundred.
        if shorthand and all(w in _DIGITS for w in words) and _DIGITS[words[0]] >= 1:
            return _DIGITS[words[0]] * 10 + _DIGITS[words[1]]
    if (len(words) == 3 and words[0] in _DIGITS and _DIGITS[words[0]] >= 2
            and words[1] == "mươi" and words[2] in _DIGITS):
        return _DIGITS[words[0]] * 10 + _DIGITS[words[2]]
    return None


def _under_thousand(words: list[str]) -> int | None:
    if len(words) >= 2 and words[0] in _DIGITS and words[1] == "trăm":
        rest = words[2:]
        if not rest:
            return _DIGITS[words[0]] * 100
        if rest[0] in {"linh", "lẻ"}:
            rest = rest[1:]
            tail = _DIGITS.get(rest[0]) if len(rest) == 1 else None
        else:
            tail = _under_hundred(rest, shorthand=True)
        return None if tail is None else _DIGITS[words[0]] * 100 + tail
    return _under_hundred(words)


def parse_spoken_money(words: list[str], suffix: str = "") -> int | None:
    """Parse explicit magnitudes or an explicit đồng/k suffix, never a bare number."""
    total, previous, start = 0, 10**12, 0
    found = False
    for index, word in enumerate(words):
        if word not in _MAGNITUDES:
            continue
        factor = _MAGNITUDES[word]
        coefficient = _under_thousand(words[start:index])
        if coefficient is None or factor >= previous:
            return None
        total += coefficient * factor
        previous, start, found = factor, index + 1, True
    remainder = words[start:]
    if remainder:
        tail = _under_thousand(remainder)
        if tail is None:
            return None
        if found and not suffix:
            # Spoken monetary ellipsis: a full hundred-plus tail after a large
            # unit denotes its next three-digit group, not literal spare đồng.
            # A bare “hai triệu năm trăm” remains ambiguous.
            if previous < 1_000_000 or "trăm" not in remainder or len(remainder) <= 2:
                return None
            total += tail * (previous // 1000)
        else:
            total += tail
    if not found and not suffix:
        return None
    if suffix == "k":
        # Do not reinterpret a phrase already containing a magnitude as thousands.
        return total * 1000 if not found else None
    return total


def _numeric_value(raw: str) -> Decimal | None:
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+|\d{1,3}(?:[.,]\d{3}){2,}", raw):
        raw = re.sub(r"[.,]", "", raw)
    elif raw.count(",") == 1 and "." not in raw:
        raw = raw.replace(",", ".")
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def parse_spoken_number(text: str) -> int | None:
    """Parse a complete cardinal span for dates/times without assigning money units."""
    text = text.lower().strip()
    if text.isascii() and text.isdigit():
        return int(text)
    words = text.split()
    if any(word in _MAGNITUDES for word in words):
        return parse_spoken_money(words, "đồng")
    return _under_thousand(words)


_UNDER_HUNDRED_WORD = "|".join((*_DIGITS, "mười", "mươi", "linh", "lẻ"))
#: A size said in words after its label: "size bốn mươi ba", "cỡ ba mươi chín".
_SPOKEN_SIZE = re.compile(
    r"(?<!\w)(size|sai|cỡ)\s+((?:" + _UNDER_HUNDRED_WORD + r")(?:\s+(?:"
    + _UNDER_HUNDRED_WORD + r"))*)(?!\w)", re.I)


def normalize_sizes(text: str) -> str:
    """A spoken shoe or clothing size as digits, only right after its label.

    Hotline speech says sizes in words; the rules read "size 43". A span that does not
    parse as one number stays as said.
    """
    def size(match: re.Match) -> str:
        words = match[2].split()
        # The span can run into a following word that is also a digit ("... ba không ạ?"):
        # the longest leading part that reads as one number is the size.
        for end in range(len(words), 0, -1):
            value = _under_hundred([word.lower() for word in words[:end]])
            if value is not None and 10 <= value < 100:
                return f"size {value}" + "".join(" " + word for word in words[end:])
        return match[0]

    return _SPOKEN_SIZE.sub(size, text)


#: How letters are said in a code read out on the phone ("ô đê" for OD), plus the letter.
_LETTER_NAMES = {"ô": "O", "o": "O", "đê": "D", "dê": "D", "a": "A", "bê": "B", "xê": "C",
                 "ê": "E", "e": "E", "gờ": "G", "giê": "G", "hát": "H", "ca": "K", "ka": "K",
                 "lờ": "L", "mờ": "M", "nờ": "N", "pê": "P", "rờ": "R", "ét": "S", "tê": "T",
                 "vê": "V", "ích": "X"}
_DIGIT_NAMES = {"không": "0", "một": "1", "hai": "2", "ba": "3", "bốn": "4", "tư": "4",
                "năm": "5", "lăm": "5", "sáu": "6", "bảy": "7", "bẩy": "7", "tám": "8", "chín": "9"}
_TRAILING = ".,;:!?"


def _code_letter(word: str) -> str | None:
    if len(word) == 1 and word.isascii() and word.isalpha():
        return word.upper()
    return _LETTER_NAMES.get(word.lower())


def _code_digits(word: str) -> str | None:
    if word.isascii() and word.isdigit():
        return word
    return _DIGIT_NAMES.get(word.lower())


def normalize_spoken_codes(text: str) -> str:
    """A code read out letter by letter and digit by digit, written as the code.

    An order or tracking number on the phone is said "O D ba không một một bảy bảy" or "ô đê
    một tám tám hai một ba". Only letters directly followed by at least four digits are
    joined, so ordinary words that happen to be letter names ("a", "ca") stay as said.
    """
    words = list(re.finditer(r"\S+", text))
    out, index, last = [], 0, 0
    while index < len(words):
        letters, cursor = [], index
        while cursor < len(words) and len(letters) < 4:
            letter = _code_letter(words[cursor].group().rstrip(_TRAILING))
            if letter is None or words[cursor].group() != words[cursor].group().rstrip(_TRAILING):
                break
            letters.append(letter)
            cursor += 1
        digits, end = [], cursor
        while letters and end < len(words):
            raw = words[end].group()
            digit = _code_digits(raw.rstrip(_TRAILING))
            if digit is None:
                break
            digits.append(digit)
            end += 1
            if raw != raw.rstrip(_TRAILING):
                break  # a comma or full stop ends the code
        if letters and sum(len(d) for d in digits) >= 4:
            tail = words[end - 1].group()
            punctuation = tail[len(tail.rstrip(_TRAILING)):]
            out.append(text[last:words[index].start()])
            out.append("".join(letters) + "".join(digits) + punctuation)
            last = words[end - 1].end()
            index = end
            continue
        index += 1
    out.append(text[last:])
    return "".join(out)


def normalize_money(text: str) -> str:
    # Grouped amounts (one or more thousands groups) after a money cue state their
    # magnitude completely, even when Whisper omits the spoken currency suffix:
    # "giá 590.000" -> "giá 590000 đồng". A single group ("590.000") is six digits,
    # so it must not be confused with a decimal; the cue disambiguates it.
    text = re.sub(
        r"(?P<cue>(?:giá(?: bán)?(?: là)?|ngân sách|phí|tổng(?: COD)?|gần|khoảng|tầm|chừng|đơn(?: hàng)?\s+(?:từ|trên))\s+)"
        r"(?P<amount>[1-9]\d{0,2}(?:[.,]\d{3})+)(?!\d|[.,]\d)"
        r"(?!\s*(?:triệu|nghìn|ngàn|tỷ|tỉ|đồng|vnđ|vnd|đ)\b)",
        lambda m: m["cue"] + re.sub(r"[.,]", "", m["amount"]) + " đồng",
        text, flags=re.I,
    )
    def grouped_tail(match: re.Match) -> str:
        coefficient = _numeric_value(match[1])
        tail = int(re.sub(r"[.,]", "", match[3]))
        factor = _MAGNITUDES[match[2].lower()]
        if coefficient is None or tail >= factor:
            return match[0]
        amount = coefficient * factor + tail
        return f"{int(amount)} đồng" if amount == amount.to_integral_value() else match[0]

    def mixed(match: re.Match) -> str:
        parts = re.findall(r"([0-9]+(?:[.,][0-9]+)*)\s*(tỷ|tỉ|triệu|nghìn|ngàn|đồng)",
                           match[0], flags=re.I)
        total, previous = Decimal(0), 10**12
        for raw, unit in parts:
            value = _numeric_value(raw)
            factor = _MAGNITUDES.get(unit.lower(), 1)
            if value is None or factor >= previous:
                return match[0]
            total += value * factor
            previous = factor
        return f"{int(total)} đồng" if total == total.to_integral_value() else match[0]

    def numeric(match: re.Match) -> str:
        number = _numeric_value(match[1])
        unit = _UNIT_ALIASES.get(match[2].lower(), match[2].lower())
        # “4 triệu 890” is incomplete: do not normalize just its leading amount
        # and make a partially interpreted value look authoritative.
        if (unit in _MAGNITUDES
                and re.match(r"\s+[0-9]", match.string[match.end():])):
            return match[0]
        factor = (1000 if unit in {"k", "nghìn", "ngàn"} else
                  1_000_000 if unit in {"tr", "triệu"} else
                  1_000_000_000 if unit in {"tỷ", "tỉ", "ty"} else 1)
        if number is None:
            return match[0]
        amount = number * factor
        if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
            return match[0]
        return f"{int(amount)} đồng"

    def spoken(match: re.Match) -> str:
        words, suffix = match[1].lower().split(), (match[2] or "").lower()
        value = parse_spoken_money(words, suffix)
        return match[0] if value is None else f"{value} đồng"

    def and_a_half(match: re.Match) -> str:
        # "năm triệu rưỡi" / "5 triệu rưỡi" is 5.5 million, not 5 million: the half
        # belongs to the magnitude just named.
        raw = match[1].lower()
        coefficient = (_numeric_value(raw) if raw[0].isdigit()
                       else _under_thousand(raw.split()))
        if coefficient is None:
            return match[0]
        factor = _MAGNITUDES[match[2].lower()]
        amount = Decimal(coefficient) * factor + factor // 2
        return f"{int(amount)} đồng" if amount == amount.to_integral_value() else match[0]

    text = _AND_A_HALF.sub(and_a_half, text)
    # Spoken first: generated “5000000 đồng” is harmless in the numeric pass.
    text = _GROUPED_TAIL.sub(grouped_tail, text)
    return _NUMERIC.sub(numeric, _SPOKEN.sub(spoken, _MIXED.sub(mixed, text)))


def money_values(text: str) -> set[int]:
    """Canonical amounts supported by explicit units in the evidence span."""
    canonical = normalize_money(text)
    return {int(match[1]) for match in re.finditer(r"(?<![\d.,])([0-9]+)\s+đồng\b", canonical)}


def spoken_budget_shorthand(text: str):
    """Yield evidence for forms like ‘ngân sách tầm một triệu hai’ (1.2M)."""
    digit = r"[1-9]|một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín"
    for match in re.finditer(
            r"(?<!\w)ngân\s+sách\s+(?:(?:của|anh|chị|trị|em|tôi|mình|là|t[ầâ]m|khoảng|tối đa)\s+){0,4}"
            rf"(?P<millions>{digit})\s+triệu\s+(?P<tenths>{digit})(?!\w)"
            rf"(?!\s+(?:{digit}|\d+|trăm|nghìn|ngàn|mươi|mười|triệu|đồng|vnd)\b)",
            text, re.I):
        yield match, (parse_spoken_number(match["millions"]) * 1_000_000
                      + parse_spoken_number(match["tenths"]) * 100_000)


def spoken_competitor_price_shorthand(text: str):
    """Read a spoken decimal million in an explicit competitor quote."""
    digit = r"[1-9]|một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín"
    for match in re.finditer(
        r"(?<!\w)(?:bên kia|đối thủ|shop khác|cửa hàng khác)\s+"
        r"(?:(?:anh|chị|em|tôi|mình|họ|thấy|đang)\s+){0,5}"
        r"(?:bán(?:\s+giá)?|giá)\s+(?:(?:có|chỉ|là|khoảng)\s+){0,2}"
        rf"(?P<millions>{digit})\s+triệu\s+(?P<tenths>{digit})(?!\w)"
        rf"(?!\s+(?:{digit}|\d+|trăm|nghìn|ngàn|mươi|mười|triệu|đồng|vnd)\b)",
        text, re.I,
    ):
        yield match, (parse_spoken_number(match["millions"]) * 1_000_000
                      + parse_spoken_number(match["tenths"]) * 100_000)
