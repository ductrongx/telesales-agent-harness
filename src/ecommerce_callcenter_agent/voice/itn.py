"""Inverse text normalization for what the customer said: "hai lăm mét vuông" → "25 mét vuông".

STT writes numbers the way they sound. The agent has to act on them (a phone number to call back, a price, a date, a
size), and a model that has to turn "không tám sáu sáu hai hai năm năm ba bốn" back into digits can slip by one digit
without anyone noticing. So the voice layer does it, by the grammar of Vietnamese numbers, not by lists of phrases:

* whole numbers: units, tens ("hai mươi", "mười lăm", "hai mươi mốt", "ba mươi tư"), hundreds ("hai trăm lẻ năm",
  "hai trăm rưỡi"), and the scales nghìn / triệu / tỷ, with the colloquial tail ("năm triệu hai" = 5.200.000,
  "ba nghìn rưỡi" = 3.500);
* digit strings (phone numbers, codes): "không chín tám bảy" → "0987"; "hai lăm" → "25";
* decimals ("hai phẩy năm" → "2,5") and percent ("mười phần trăm" → "10%");
* dates and times, where a number only needs to sit next to "ngày / tháng / mùng / giờ / phút ..." to be read as one;
* codes spelled letter by letter after a cue ("mã", "sku", "model", "size"), snapped to a catalog code when one fits.

The rule that matters most is to leave the words alone when they could mean something else. "một chút", "hai ba ngày"
(two or three days), "năm sáu triệu" (five or six million), "ba không?" (three, is that right?), "mười năm" (ten years,
not fifteen) stay as spoken: the agent reads words well, and a wrong digit is worse than no digit.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_DIGIT = {"không": 0, "một": 1, "hai": 2, "ba": 3, "bốn": 4, "năm": 5, "sáu": 6, "bảy": 7, "bẩy": 7, "tám": 8, "chín": 9}
_SCALE = {"nghìn": 1_000, "ngàn": 1_000, "triệu": 1_000_000, "tỷ": 1_000_000_000, "tỉ": 1_000_000_000}
_MULTIPLIER = frozenset(("mươi", "chục", "trăm", *_SCALE))
_ZERO_FILLER = frozenset(("lẻ", "linh"))

#: A bare digit word is a number only beside one of these (otherwise "một chút", "năm nay", "hai bên" stay words).
#: After: what a number names (a day, a month, a house, a district ...). Before: a unit of measure or a counting word
#: (a classifier: "hai cái", "một máy"). Both are closed classes of the language, not phrases to match.
_AFTER_CUE = frozenset(("ngày", "tháng", "mùng", "mồng", "số", "size", "cỡ", "mã", "model", "tầng", "phòng", "giờ",
                        "phút", "kém", "lầu", "block", "tòa", "quận", "phường", "ngõ", "ngách", "hẻm", "đường", "căn",
                        "lô", "tổ", "khu", "thứ"))
_BEFORE_UNIT = frozenset((
    "giờ", "phút", "giây", "ngày", "tuần", "tháng", "tuổi", "người", "mét", "m", "cm", "mm", "km", "ki", "kg", "ký",
    "gam", "lít", "đồng", "đ", "độ", "inch", "lõi", "tầng", "phòng", "lần", "bước", "chục",
    # counting words
    "cái", "chiếc", "con", "cây", "quả", "trái", "bộ", "đôi", "cặp", "bình", "chai", "hộp", "thùng", "gói", "túi", "lọ",
    "cuốn", "quyển", "tờ", "tấm", "viên", "lon", "ly", "cốc", "bó", "món", "máy", "sản", "đơn", "mẫu", "loại", "màu"))
#: Before a 2-digit run only these count as a field being dictated ("số hai hai").
_FIELD_CUE = frozenset(("số", "mã", "đuôi", "sđt", "model", "sku", "đơn"))
_RANGE_WORDS = frozenset(("mấy", "vài"))
_DATE_CUE = frozenset(("ngày", "mùng", "mồng"))
#: "năm" before a number is the word year when a month / a number / one of these comes right before it.
_YEAR_LEAD = frozenset(("sinh", "vào", "trong", "từ", "đến", "tới", "hết", "cuối", "đầu", "hồi", "sau", "qua", "tháng"))

_LETTERS = {
    "a": "A", "ây": "A", "bê": "B", "bi": "B", "xê": "C", "xi": "C", "dê": "D", "đê": "D", "đi": "D", "ê": "E",
    "ép": "F", "ef": "F", "giê": "G", "gi": "G", "hát": "H", "ếch": "H", "hắt": "H", "ai": "I", "giây": "J",
    "jây": "J", "ca": "K", "kây": "K", "e lờ": "L", "eo": "L", "em mờ": "M", "em": "M", "en nờ": "N", "en": "N",
    "ô": "O", "âu": "O", "pê": "P", "pi": "P", "quy": "Q", "kiu": "Q", "e rờ": "R", "ét": "S", "ex": "S",
    "tê": "T", "ti": "T", "u": "U", "diu": "U", "vê": "V", "vi": "V", "vê kép": "W", "đắp liu": "W", "ích": "X",
    "i dài": "Y", "quai": "Y", "zét": "Z", "di": "Z", "i": "I", "e": "E",
}
#: Spoken as ordinary words too, so a lone one is not a letter ("em", "a" ...): they count only inside a longer code.
_AMBIGUOUS_LETTERS = frozenset(("a", "e", "i", "u", "ô", "ê", "em", "en", "ai", "ba", "ca", "di", "gi", "eo", "âu", "quy"))
_CODE_CUE = frozenset(("mã", "sku", "model", "size", "cỡ"))
_CODE_CUE_PAIRS = (("ký", "hiệu"), ("phiên", "bản"))
_MAX_CODE_TOKENS = 12


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _group_digits(value: int) -> str:
    return f"{value:,}".replace(",", ".")


# -- numbers -----------------------------------------------------------------------------------------------------


def _digit_ok(token: str, *, allow_five: bool = True) -> bool:
    return token in _DIGIT and token != "không" and (allow_five or token != "năm")


def _tens(t: list[str], i: int) -> tuple[int, int] | None:
    """mười [x] / d mươi [x] / d chục: 10-99 (the unit after "mười" and "mươi" is not "năm": that is "lăm")."""
    n = len(t)
    if i >= n:
        return None
    if t[i] == "mười":
        value, j = 10, i + 1
        if j < n and t[j] == "lăm":
            return 15, j + 1
        if j < n and _digit_ok(t[j], allow_five=False):
            return 10 + _DIGIT[t[j]], j + 1
        return value, j
    if t[i] in _DIGIT and t[i] not in ("không", "một") and i + 1 < n:
        d = _DIGIT[t[i]]
        if t[i + 1] == "mươi":
            j = i + 2
            if j < n:
                if t[j] == "mốt":
                    return d * 10 + 1, j + 1
                if t[j] == "lăm":
                    return d * 10 + 5, j + 1
                if t[j] == "tư":
                    return d * 10 + 4, j + 1
                if _digit_ok(t[j], allow_five=False):
                    return d * 10 + _DIGIT[t[j]], j + 1
            return d * 10, j
        if t[i + 1] == "chục":
            return d * 10, i + 2
    if t[i] == "một" and i + 1 < n and t[i + 1] == "chục":
        return 10, i + 2
    return None


def _group(t: list[str], i: int, *, after_scale: bool) -> tuple[int, int] | None:
    """0-999 spoken as hundreds / tens / a unit. ``after_scale``: "không trăm hai mươi sáu" is allowed."""
    n = len(t)
    if i >= n:
        return None
    if i + 1 < n and t[i + 1] == "trăm" and (t[i] in _DIGIT and (t[i] != "không" or after_scale)):
        value, j = _DIGIT[t[i]] * 100, i + 2
        if j + 1 < n and t[j] in _ZERO_FILLER and _digit_ok(t[j + 1]):
            return value + _DIGIT[t[j + 1]], j + 2
        rest = _tens(t, j)
        if rest:
            return value + rest[0], rest[1]
        if j < n and t[j] == "rưỡi":
            return value + 50, j + 1
        if j < n and _digit_ok(t[j], allow_five=False) and not (j + 1 < n and t[j + 1] in _MULTIPLIER):
            return value + _DIGIT[t[j]] * 10, j + 1          # "hai trăm ba" = 230
        return value, j
    tens = _tens(t, i)
    if tens:
        return tens
    if _digit_ok(t[i]):                                           # a lone "không" is never a number here ("nghìn không?")
        return _DIGIT[t[i]], i + 1
    return None


def _number(t: list[str], i: int) -> tuple[int | None, int, bool] | None:
    """A whole number starting at ``i``: (value, end, used_a_scale)."""
    n = len(t)
    total, pos, scale_value, rank = 0, i, 0, 4
    used_scale = False
    while True:
        part = _group(t, pos, after_scale=used_scale)
        if part is None:
            break
        value, end = part
        scale = _SCALE.get(t[end]) if end < n else None
        if scale is not None and (rank > {1_000_000_000: 3, 1_000_000: 2, 1_000: 1}[scale]):
            total += value * scale
            rank = {1_000_000_000: 3, 1_000_000: 2, 1_000: 1}[scale]
            pos, scale_value, used_scale = end + 1, scale, True
            continue
        if not used_scale:
            return value, end, False
        lone_digit = end == pos + 1 and t[pos] in _DIGIT
        if lone_digit and t[pos] == "năm":
            break                                                  # "hai triệu năm": the word year
        if lone_digit and value:
            total += value * scale_value // 10                      # "năm triệu hai" = 5,2 triệu
        elif value >= 100 and scale_value >= 1_000_000:
            total += value * (scale_value // 1000)                  # "ba triệu hai trăm chín mươi" = 3.290.000
        elif value and scale_value >= 1_000_000:
            return None, end, True                                  # "ba triệu hai mươi": no telling what the 20 is
        else:
            total += value
        pos = end
        break
    if not used_scale:
        return None
    if pos + 1 < n and t[pos] in _ZERO_FILLER and _digit_ok(t[pos + 1]) and t[pos - 1] in _SCALE:
        total += _DIGIT[t[pos + 1]]
        pos += 2
    elif pos < n and t[pos] == "rưỡi" and t[pos - 1] in _SCALE:
        total += scale_value // 2
        pos += 1
    return total, pos, True


def _starts_compound(t: list[str], j: int) -> bool:
    """Whether token ``j`` begins a number made with tens / hundreds / scales (not a bare digit run)."""
    if j >= len(t):
        return False
    if t[j] == "mười":
        return True
    return t[j] in _DIGIT and j + 1 < len(t) and t[j + 1] in _MULTIPLIER


# -- the pass over a sentence --------------------------------------------------------------------------------------


@dataclass
class Itn:
    """Rewrites spoken numbers, dates, times, amounts and spelled codes in a lower-case sentence."""

    #: Catalog codes ("SKU-AP-X"): a spelled code that matches one (ignoring dashes and case) is written as it.
    codes: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        self._by_key = {re.sub(r"[^A-Z0-9]", "", code.upper()): code for code in self.codes}

    def __call__(self, text: str) -> str:
        return self.normalize(text)

    def normalize(self, text: str) -> str:
        tokens = _nfc(text).split()
        if not tokens:
            return text
        out: list[str] = []
        i, n = 0, len(tokens)
        low = [token.casefold() for token in tokens]
        while i < n:
            piece = self._code(tokens, low, i) or self._number_at(tokens, low, i, out)
            if piece is None:
                out.append(tokens[i])
                i += 1
                continue
            text_out, end = piece
            out.extend(text_out)
            i = end
        return " ".join(out)

    # -- numbers ---------------------------------------------------------------------------------------------------

    def _number_at(self, tokens: list[str], low: list[str], i: int, out: list[str]) -> tuple[list[str], int] | None:
        n = len(low)
        token = low[i]
        prev = low[i - 1] if i else ""
        if token == "tư" and prev in ("tháng", "ngày", "mùng", "mồng", "thứ"):
            return self._finish(["4"], i + 1, low)
        if token not in _DIGIT and token != "mười":
            return None
        if token == "năm" and self._is_year_marker(low, i):
            return None                                          # the word "year": "tháng mười năm hai không hai sáu"
        # A run of bare digits up to the next number that is made with tens / hundreds / scales.
        j = i
        while j < n and (low[j] in _DIGIT or (low[j] == "lăm" and j > i)) and not _starts_compound(low, j):
            j += 1
        if j > i and _starts_compound(low, j):                   # "ba bốn trăm": a range, say nothing about it
            compound = _number(low, j)
            end = compound[1] if compound else j + 1
            return tokens[i:end], end
        if j > i:
            return self._digit_run(low, i, j) or (tokens[i:j], j)      # not sure: the whole run stays as spoken
        if token == "mười" and i + 1 < n and low[i + 1] in _RANGE_WORDS:
            return None                                          # "mười mấy"
        parsed = _number(low, i)
        if parsed is None:
            return None
        value, end, scaled = parsed
        if value is None:
            return tokens[i:end], end
        # Dots only where an amount needs them; "2025" (a year, a model) stays as it is.
        return self._finish([_group_digits(value) if scaled and value >= 10_000 else str(value)], end, low)

    def _digit_run(self, low: list[str], i: int, j: int) -> tuple[list[str], int] | None:
        digits = [str(_DIGIT[t]) if t in _DIGIT else "5" for t in low[i:j]]
        length = j - i
        prev = low[i - 1] if i else ""
        if length == 1:
            if not self._bare_digit_ok(low, i):
                return None
        elif length == 2:
            shorthand = low[j - 1] == "lăm" and "không" not in low[i:j]          # "hai lăm" = 25
            field = prev in _FIELD_CUE or prev in _DATE_CUE                      # "số hai hai", "ngày hai hai"
            dictated = (i == 0 and j == len(low)) or field                      # a chunk of a number said on its own
            if not (shorthand or dictated) or (low[j - 1] == "không" and not field):
                return None                                                      # "ba không?" is a question
        return self._finish(["".join(digits)], j, low)

    def _bare_digit_ok(self, low: list[str], i: int) -> bool:
        token = low[i]
        if token == "không":
            return False
        prev = low[i - 1] if i else ""
        nxt = low[i + 1] if i + 1 < len(low) else ""
        if token == "năm" and (nxt in _DIGIT or nxt == "mười" or _starts_compound(low, i + 1)):
            return False                                          # "năm hai nghìn không trăm ...": the word year
        if nxt in ("phẩy", "chấm") and i + 2 < len(low) and low[i + 2] in _DIGIT:
            return True
        if nxt in ("đến", "tới") and i + 2 < len(low) and (low[i + 2] in _DIGIT or low[i + 2] == "mười"):
            return True                                           # "hai đến ba ngày"
        return prev in _AFTER_CUE or nxt in _BEFORE_UNIT or nxt == "phần"

    @staticmethod
    def _is_year_marker(low: list[str], i: int) -> bool:
        nxt = low[i + 1] if i + 1 < len(low) else ""
        if not (nxt in _DIGIT or nxt == "mười"):
            return False
        prev = low[i - 1] if i else ""
        return prev in _DIGIT or prev in ("mười", "tư") or prev in _YEAR_LEAD

    def _finish(self, pieces: list[str], end: int, low: list[str]) -> tuple[list[str], int]:
        """A number was read at [.., end): decimals and percent attach to it."""
        text = pieces[0]
        n = len(low)
        if end + 1 < n and low[end] in ("phẩy", "chấm") and low[end + 1] in _DIGIT:
            k = end + 1
            while k < n and (low[k] in _DIGIT or (low[k] == "lăm" and k > end + 1)):
                k += 1
            text += "," + "".join(str(_DIGIT.get(t, 5)) for t in low[end + 1:k])
            end = k
        if end + 1 < n and low[end] == "phần" and low[end + 1] == "trăm":
            return [text + "%"], end + 2
        return [text], end

    # -- spelled codes ---------------------------------------------------------------------------------------------

    def _code(self, tokens: list[str], low: list[str], i: int) -> tuple[list[str], int] | None:
        """"mã ét ca u ây pi ích" → "SKU-AP-X": letters (and the digits among them) read after a cue word."""
        cue_len = 1 if low[i] in _CODE_CUE else 2 if any(low[i:i + 2] == list(pair) for pair in _CODE_CUE_PAIRS) else 0
        if not cue_len:
            return None
        n = len(low)
        pos, chars, strong, letters = i + cue_len, [], False, 0
        while pos < n and len(chars) < _MAX_CODE_TOKENS:
            two = " ".join(low[pos:pos + 2])
            if " " in two and two in _LETTERS:
                chars.append(_LETTERS[two])
                pos += 2
                letters += 1
                strong = True
            elif low[pos] in _LETTERS:
                chars.append(_LETTERS[low[pos]])
                pos += 1
                letters += 1
                strong = strong or low[pos - 1] not in _AMBIGUOUS_LETTERS
            elif low[pos] in _DIGIT and letters and not self._digit_continues(low, pos):
                chars.append(str(_DIGIT[low[pos]]))
                pos += 1
            else:
                break
        if not letters or not (strong or len(chars) >= 3):
            return None
        code = "".join(chars)
        if code not in self._by_key and code.startswith("SKU") and len(code) > 3:
            code = "SKU-" + code[3:]                                  # how every catalog code is written
        return [*tokens[i:i + cue_len], self._by_key.get(re.sub(r"[^A-Z0-9]", "", code), code)], pos

    @staticmethod
    def _digit_continues(low: list[str], pos: int) -> bool:
        """The digit is the start of a tens / hundreds number ("size X ba mươi chín"), not a spelled digit."""
        nxt = low[pos + 1] if pos + 1 < len(low) else ""
        return nxt in _MULTIPLIER or nxt in ("lăm", "mốt", "mười")


def catalog_codes(path=None) -> frozenset[str]:
    """The product codes of the catalog ("SKU-AP-X"), so a spelled code can be written the way the catalog has it."""
    import json

    from ecommerce_callcenter_agent.catalog.provider import active_catalog

    if path is None:
        return frozenset(product["sku"] for product in active_catalog().products())

    try:
        with open(path, encoding="utf-8") as stream:
            return frozenset(product["sku"] for product in json.load(stream)["products"])
    except (OSError, ValueError, KeyError, TypeError):
        return frozenset()
