"""Representation-only, reference-independent ASR scoring normalization."""
import datetime
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

_NAME_PHONETICS_PATH = Path(__file__).resolve().parents[3] / "configs" / "asr_name_phonetics.json"

NORMALIZATION_POLICY = (
    "Symmetric NFC/lowercase and representation-only Vietnamese number/code verbalization; "
    "read Latin letters in identifiable codes using fixed Vietnamese letter names, "
    "expand numeric calendar/time/unit notation, preserve relative dates and ordinary words, "
    "then remove punctuation and collapse whitespace. "
    "No business ITN, reference-derived substitutions, or lexical error repair."
)

_DIGIT_WORDS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_LETTER_NAMES = {
    "a": "a", "b": "bê", "c": "xê", "d": "dê", "e": "e", "f": "ép",
    "g": "giê", "h": "hát", "i": "i", "j": "giây", "k": "ca", "l": "e lờ",
    "m": "em mờ", "n": "en nờ", "o": "ô", "p": "pê", "q": "quy", "r": "e rờ",
    "s": "ét", "t": "tê", "u": "u", "v": "vê", "w": "vê kép",
    "x": "ích", "y": "i dài", "z": "zét",
}
_NUMBER_WORDS = frozenset((*_DIGIT_WORDS, "mười", "mươi", "mốt", "tư", "lăm",
                           "trăm", "nghìn", "ngàn", "triệu", "tỷ", "lẻ", "linh"))
_NUMBER_START = r"(?:\d+|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")(?!\w)"
_CODE = re.compile(
    r"(?<![\w/.,])[A-Za-z0-9]+(?:[.,]\d+)?(?:-[A-Za-z0-9]+(?:[.,]\d+)?)*(?![\w/]|[.,]\d)")
_CODE_CUE = (
    r"(?<!\w)(?:mã(?:\s+(?:sản\s+phẩm|đơn(?:\s+hàng)?|hàng))?|sku|model|size|cỡ|"
    r"ký\s+hiệu|chữ(?:\s+cái)?|phiên\s+bản|loại|mẫu)"
)
_AFTER_CODE_CUE = re.compile(_CODE_CUE + r"\s*[:#]?\s*$", re.I)
_SPACED_CODE = re.compile(r"(?<!\w)([A-Za-z](?:\s+[A-Za-z]){1,})(?!\w)")
_CODE_PREFIX = re.compile(r"(?<!\w)[A-Za-z]{1,4}(?=\s+" + _NUMBER_START + r")", re.I)
_VI_SYLLABLE = re.compile(
    r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnpqrstvx])?"
    r"[aeiouy]+(?:ng|nh|ch|[cmnpt])?$", re.I)
_LETTER_READINGS = {name: char for char, name in _LETTER_NAMES.items()}
_LETTER_READINGS.update({
    "ây": "a", "bi": "b", "bờ": "b", "xi": "c", "si": "c", "đi": "d",
    "ép phờ": "f", "gờ": "g", "hắt": "h", "eo": "l", "el": "l",
    "em": "m", "en": "n", "pi": "p", "kiu": "q", "rờ": "r",
    "ét xì": "s", "sờ": "s", "ích xì": "x", "ích xờ": "x", "ex": "x",
    "y dài": "y", "wai": "y", "dét": "z", "giét": "z",
})
_SPOKEN_LETTER = re.compile(
    "(?:" + "|".join(re.escape(name).replace(r"\ ", r"\s+")
                    for name in sorted(_LETTER_READINGS, key=len, reverse=True))
    + r")(?!\w)", re.I)
_SPOKEN_NUMBER = re.compile(_NUMBER_START, re.I)
_READ_CODE_CUE = re.compile(
    r"(?P<cue>" + _CODE_CUE + r"\s*[:#]?\s+)(?P<tail>[^\n,;!?]+)", re.I)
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
    words: list[str] = []
    groups = []
    while value:
        value, group = divmod(value, 1000)
        groups.append(group)
    if len(groups) > len(_SMALL):
        return " "
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if group:
            words.append(_under_thousand(group, full=bool(words) and group < 100))
            if _SMALL[index]:
                words.append(_SMALL[index])
    return " ".join(words)


def _verbalize(raw: str) -> str:
    grouped = re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw)
    if grouped:
        digits = re.sub(r"[.,]", "", raw)
    elif re.fullmatch(r"\d+[.,]\d+", raw):
        left, right = re.split(r"[.,]", raw)
        return (_integer_words(int(left)) + " phẩy "
                + " ".join(_DIGIT_WORDS[int(char)] for char in right))
    elif raw.isdecimal():
        digits = raw
    else:
        return raw
    if len(digits) > 1 and digits.startswith("0"):
        return " ".join(_DIGIT_WORDS[int(char)] for char in digits)
    words = _integer_words(int(digits))
    return words if words.strip() else raw


def _spell_code(raw: str) -> str:
    parts = re.findall(r"[A-Za-z]+|\d+(?:[.,]\d+)*", raw)
    return " ".join(
        " ".join(_LETTER_NAMES.get(char.lower(), char.lower()) for char in part)
        if part.isalpha() else part
        for part in parts
    )


def _normalize_letter_readings(match: re.Match[str]) -> str:
    """Canonicalize spoken alphabet variants only in an explicit code field."""
    tail = match["tail"]
    parts = []
    letters = 0
    numeric = False
    end = 0
    while end < len(tail):
        begin = end + len(tail[end:]) - len(tail[end:].lstrip())
        letter = _SPOKEN_LETTER.match(tail, begin)
        number = _SPOKEN_NUMBER.match(tail, begin) if letter is None else None
        if letter is not None:
            reading = " ".join(letter[0].lower().split())
            parts.append(_LETTER_NAMES[_LETTER_READINGS[reading]])
            letters += 1
            end = letter.end()
        elif number is not None:
            parts.append(number[0])
            numeric = True
            end = number.end()
        else:
            break
    single_letter = (re.search(r"(?:size|cỡ|chữ)", match["cue"], re.I)
                     and not tail[end:].strip())
    if letters and (numeric or letters > 1 or single_letter):
        return match["cue"] + " ".join(parts) + tail[end:]
    return match[0]


def _verbalize_codes(text: str) -> str:
    """Spell code syntax, not ordinary words, brand names or measurement units."""
    text = _READ_CODE_CUE.sub(_normalize_letter_readings, text)
    def has_cue(source: str, start: int) -> bool:
        return bool(_AFTER_CODE_CUE.search(source[max(0, start - 50):start]))

    def token(match: re.Match[str]) -> str:
        raw = match[0]
        letters = re.findall(r"[A-Za-z]+", raw)
        if not letters:
            return raw
        cue = _AFTER_CODE_CUE.search(match.string[max(0, match.start() - 50):match.start()])
        explicit = cue is not None
        identifier = raw.lower().startswith("sku-") or (
            cue is not None and re.match(r"(?:mã|sku|ký|chữ)(?!\w)", cue[0], re.I))
        # Numeric-leading measurements and clocks are handled by their own passes.
        if raw[0].isdigit() and not explicit:
            return raw
        if raw.lower() in {"m2", "m3"} and raw.islower() and not explicit:
            return raw
        has_digits = any(char.isdigit() for char in raw)
        if not has_digits and raw.lower() != "sku" and not raw.lower().startswith("sku-"):
            # A cue such as "mẫu" also precedes ordinary brand names.
            # Letter-only identifiers need acronym syntax, not just a cue.
            acronym = raw.isupper() or (
                len(raw) <= 3 and not _VI_SYLLABLE.fullmatch(raw)
                and not any(char in "aeiouy" for char in raw.lower()))
            field_code = identifier and not _VI_SYLLABLE.fullmatch(raw)
            if not explicit or not (field_code or (acronym and len(raw) <= 4)):
                return raw
        if any(len(part) > 4 for part in letters) and not identifier:
            return raw
        return _spell_code(raw)

    text = _CODE.sub(token, text)
    def spaced(match: re.Match[str]) -> str:
        raw = match[0]
        consonant = any(char.lower() in "bcdfghjklmnpqrstvwxz" for char in raw)
        numeric = re.match(r"\s+" + _NUMBER_START, match.string[match.end():], re.I)
        return _spell_code(raw) if consonant or numeric or has_cue(match.string, match.start()) else raw

    text = _SPACED_CODE.sub(spaced, text)

    def prefix(match: re.Match[str]) -> str:
        raw = match[0]
        lower = raw.lower()
        if has_cue(match.string, match.start()) and (
                raw.isupper() or len(raw) == 1
                or (len(raw) <= 2 and not _VI_SYLLABLE.fullmatch(lower))):
            return _spell_code(raw)
        # Lowercase consonant runs such as "ax bốn mươi" remain identifiable.
        # A valid ordinary syllable such as "mua hai" must never be spelled out.
        if not _VI_SYLLABLE.fullmatch(lower) and (len(raw) <= 2 or raw.isupper()):
            return _spell_code(raw)
        return raw

    text = _CODE_PREFIX.sub(prefix, text)

    def single(match: re.Match[str]) -> str:
        raw = match[0]
        if raw.lower() == "y" and re.match(r"\s+tế(?!\w)", match.string[match.end():], re.I):
            return raw
        before = match.string[:match.start()]
        previous = re.search(r"([A-Za-z]{3,})\s+$", before)
        brand_like = previous and not _VI_SYLLABLE.fullmatch(previous[1])
        if has_cue(match.string, match.start()) or brand_like:
            return _LETTER_NAMES[raw.lower()]
        return raw

    return re.sub(r"(?<!\w)[A-Za-z](?!\w)", single, text)

_NUMBER = re.compile(r"(?<![\w/.,])\d+(?:[.,]\d+)*(?![\w/]|[.,]\d)")
_UNITS = {
    "m²": "mét vuông", "m2": "mét vuông", "m³": "mét khối", "m3": "mét khối",
    "m": "mét", "km": "ki lô mét", "cm": "xen ti mét", "mm": "mi li mét",
    "kg": "ki lô gam", "g": "gam", "l": "lít", "ml": "mi li lít",
    "%": "phần trăm",
}
_UNIT = re.compile(r"(?<=\d)\s*(" + "|".join(_UNITS) + r")(?!\w)")


@lru_cache(maxsize=1)
def _phonetic_replacements() -> tuple[tuple[re.Pattern[str], str], ...]:
    """English brand/model spellings -> spoken-Vietnamese phonetic form (longest first)."""
    if not _NAME_PHONETICS_PATH.is_file():
        return ()
    mapping = json.loads(_NAME_PHONETICS_PATH.read_text(encoding="utf-8-sig"))
    entries = []
    for key, phonetic in mapping.items():
        if not isinstance(key, str) or not isinstance(phonetic, str) or not key.strip():
            continue
        entries.append((re.compile(rf"(?<!\w){re.escape(key)}(?!\w)", re.I), phonetic, len(key)))
    entries.sort(key=lambda entry: -entry[2])
    return tuple((regex, phonetic) for regex, phonetic, _ in entries)


def _phoneticize_brands(text: str) -> str:
    """Convert recognized English spellings to their spoken-Vietnamese form."""
    for regex, phonetic in _phonetic_replacements():
        text = regex.sub(lambda _match: phonetic, text)
    return text


def normalize_asr_text(text: str) -> str:
    """Normalize number and code spellings for scoring, without business ITN."""
    text = _phoneticize_brands(_verbalize_codes(unicodedata.normalize("NFC", text)).lower())

    def calendar_day(day: int, month: int, year: int | None = None) -> str | None:
        try:
            datetime.date(year or 2000, month, day)
        except ValueError:
            return None
        result = f"ngày {_integer_words(day)} tháng {_integer_words(month)}"
        return result + (f" năm {_integer_words(year)}" if year is not None else "")

    # Normalize complete slash-date ranges before individual slash dates.
    def full_date_range(m: re.Match[str]) -> str:
        first = calendar_day(int(m[1]), int(m[2]), int(m[3]) if m[3] else None)
        second = calendar_day(int(m[4]), int(m[5]), int(m[6]) if m[6] else None)
        return f"{first} đến {second}" if first and second else m.group(0)
    text = re.sub(
        r"(?<!\w)(?:ngày\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{4}))?"
        r"\s*[-–]\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![\w/])",
        full_date_range, text)

    # Shared-month range must precede generic slash-date recognition.
    def month_range(m: re.Match[str]) -> str:
        first, last, month = (int(m[index]) for index in (1, 2, 3))
        year = int(m[4]) if m[4] else None
        if first > last:
            return m.group(0)
        valid = calendar_day(first, month, year) and calendar_day(last, month, year)
        return (f"ngày {_integer_words(first)} đến {_integer_words(last)} tháng {_integer_words(month)}"
                + (f" năm {_integer_words(year)}" if year is not None else "")
                if valid else m.group(0))
    text = re.sub(
        r"(?<!\w)(?:ngày\s+)?(\d{1,2})\s*[-–]\s*(\d{1,2})/(\d{1,2})"
        r"(?:/(\d{4}))?(?![\w/])", month_range, text)
    def slash_date(m: re.Match[str]) -> str:
        result = calendar_day(int(m[1]), int(m[2]), int(m[3]) if m[3] else None)
        return result or m.group(0)
    text = re.sub(r"(?<![\w\d])(?:ngày\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?![/\d])",
                  slash_date, text)

    def iso_date(m: re.Match[str]) -> str:
        return calendar_day(int(m[3]), int(m[2]), int(m[1])) or m.group(0)
    text = re.sub(r"(?<!\w)(?:ngày\s+)?(\d{4})-(\d{2})-(\d{2})(?!\w)", iso_date, text)

    def hyphen_date(m: re.Match[str]) -> str:
        if not m[1] and not m[4]:
            return m.group(0)
        return calendar_day(int(m[2]), int(m[3]), int(m[4]) if m[4] else None) or m.group(0)

    text = re.sub(
        r"(?<![\w/-])(ngày\s+)?(\d{1,2})-(\d{1,2})(?:-(\d{4}))?(?![\w/-])",
        hyphen_date, text)
    text = re.sub(r"(?<!\w)ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?!\d)",
                  lambda m: calendar_day(int(m[1]), int(m[2])) or m.group(0), text)


    def clock(m: re.Match[str]) -> str:
        hour, minute = int(m[1]), int(m[2] or 0)
        if hour > 23 or minute > 59:
            return m.group(0)
        return (_integer_words(hour) + " giờ"
                + (" " + _integer_words(minute) if minute else ""))

    text = re.sub(r"(?<!\w)(\d{1,2}):(\d{2})(?!\w)", clock, text)
    text = re.sub(r"(?<!\w)(\d{1,2})h(\d{2})?(?!\w)", clock, text)
    # Expand the unit only, leaving signs and range endpoints for the next pass.
    text = _UNIT.sub(lambda m: " " + _UNITS[m[1]], text)

    # Grouped leading-zero sequences are phones/digit strings, not quantities.
    def phone(m: re.Match[str]) -> str:
        digits = "".join(char for char in m[0] if char.isdecimal())
        if not 9 <= len(digits) <= 11:
            return m[0]
        return " ".join(_DIGIT_WORDS[int(char)] for char in digits)

    text = re.sub(r"(?<![\w/])0\d{0,3}(?:[ .-]\d{2,4})+(?![\w/])", phone, text)
    # Preserve model identity while making its numeric suffix comparable to spoken digits.
    text = re.sub(r"(?<!\w)([a-z]+)(\d+)(?!\w|[.,]\d)",
                  lambda m: m[1] + " " + _verbalize(m[2]), text)
    # Leading minus is a sign; hyphens between values are ranges, and code hyphens remain lexical.
    def signed(raw: str) -> str:
        return "âm " + _verbalize(raw[1:]) if raw.startswith("-") else _verbalize(raw)

    text = re.sub(
        r"(?<![\w/.-])(-?\d+(?:[.,]\d+)*)\s*[-–]\s*(-?\d+(?:[.,]\d+)*)"
        r"(?![\w/]|[.,]\d)",
        lambda m: signed(m[1]) + " đến " + signed(m[2]), text)
    text = re.sub(r"(?<![\w/-])-(\d+(?:[.,]\d+)*)(?!\w|[.,]\d)",
                  lambda m: "âm " + _verbalize(m[1]), text)
    text = _NUMBER.sub(lambda m: _verbalize(m.group()), text)
    text = "".join(c if c.isalnum() or c.isspace() else " " for c in text)
    text = _verbalize_codes(text)
    # Punctuation in unsupported notation must not leave standalone digits that
    # would change representation on a second normalization pass.
    text = _NUMBER.sub(lambda m: _verbalize(m.group()), text)
    return re.sub(r"\s+", " ", text).strip()
