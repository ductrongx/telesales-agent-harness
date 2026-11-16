"""Rule-only BTC speech annotations, with verbatim evidence and no ground-truth input.

Version 2. The rules are written against *classes* of Vietnamese agent wording, found by
reading random samples of utterances the rules had never been tuned on (see
``scripts/dev/sample_extraction.py``), not against the wording of particular test calls.

Design, in the order the text is processed:

1. **Canonical numerals.** Money, counts, percentages and dates said in words ("năm triệu
   rưỡi", "bảy ngày", "mười lăm phần trăm", "ngày hai mươi hai tháng mười") are rewritten as
   digits before any rule runs. The ``text`` evidence of every annotation stays verbatim.
2. **Clauses.** Sentences are split on ``;``, non-numeric commas and contrastive
   conjunctions; every rule decides inside one clause, so a hedge in one clause ("…chưa xác
   minh được") no longer erases a plain statement in the next.
3. **Claims are bound to their nearest cue** in the clause, and carry an assertion status.
   A figure the agent rejects ("không phải 14 ngày"), attributes to the customer ("như chị
   đọc trên web"), cannot vouch for ("chưa xác minh") or states as a condition ("khi còn
   hàng") is **kept, under a prefixed field** (``negated:``, ``customer:``…). The grader
   only scores BTC field names, so such a figure is visible for audit and never counted as
   an assertion. Nothing is silently dropped.
4. **Claims name their product** (``sku``) when the clause or sentence names one from the
   catalog, so a price of a compared product is identifiable as such.
5. **Question slots are the thing asked**, not any attribute word in the sentence: an
   attribute next to an interrogative or after a request verb. A yes/no proposal by the
   agent is ``action_offer``, a "cần hỗ trợ gì thêm" is ``courtesy``, and anything else is
   ``unknown`` -- never a harmless-looking default.

Values are never replaced with a tool result or an expected answer.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from ecommerce_callcenter_agent.perception.numbers import money_values, normalize_money, parse_spoken_number

EXTRACTOR_VERSION = "2.3.0"


def extractor_fingerprint() -> dict:
    """Version and content hash of this module, for the run manifest."""
    digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return {"method": "deterministic rules", "version": EXTRACTOR_VERSION,
            "module": "ecommerce_callcenter_agent.evaluation.speech_rules", "sha256": digest}


# -- text helpers ---------------------------------------------------------------------

def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.translate(str.maketrans({"đ": "d", "Đ": "d"})))
    return re.sub(r"\s+", " ", "".join(c for c in folded if not unicodedata.combining(c)).casefold()).strip()


def _fold_aligned(text: str) -> str:
    """Accent-free lowercase with one output character per input character."""
    out = []
    for char in unicodedata.normalize("NFC", text):
        if char in "đĐ":
            out.append("d")
            continue
        base = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
        out.append((base or char)[:1].casefold() or char)
    return "".join(out)


def _sentences(text: str):
    start = 0
    for i, char in enumerate(text):
        numeric_punctuation = (char in ".," and 0 < i < len(text) - 1
                               and text[i - 1].isdigit() and text[i + 1].isdigit())
        if char in ".!?;\n" and not numeric_punctuation:
            if part := text[start:i + 1].strip():
                yield part
            start = i + 1
    if part := text[start:].strip():
        yield part


_CLAUSE_SPLIT = re.compile(r"(?<!\d),(?!\d)\s*|;\s*|\s+(?:nhưng|nhưng mà|tuy nhiên|còn nếu)\s+", re.I)


def _joined_clauses(text: str):
    """``(sentence, clause, joint)``; joint is how the clause attaches to the previous one:
    ``start`` of a sentence, ``comma`` continuation, or ``contrast`` ("nhưng", ";")."""
    for sentence in _sentences(text):
        position, joint = 0, "start"
        for match in _CLAUSE_SPLIT.finditer(sentence):
            part = sentence[position:match.start()].strip()
            if part:
                yield sentence, part, joint
            joint = "comma" if match.group().strip() == "," else "contrast"
            position = match.end()
        part = sentence[position:].strip()
        if part:
            yield sentence, part, joint


def _clauses(text: str):
    for sentence, clause, _ in _joined_clauses(text):
        yield sentence, clause


# -- canonical numerals ---------------------------------------------------------------

_NUMBER_WORDS = ("không", "một", "mốt", "hai", "ba", "bốn", "tư", "năm", "lăm", "sáu", "bảy",
                 "tám", "chín", "mười", "mươi", "trăm", "linh", "lẻ")
_WORD = "|".join(_NUMBER_WORDS)
_SPAN = rf"(?:{_WORD})(?:\s+(?:{_WORD}))*"
_UNIT = (r"ngày|tháng|năm|tuần|giờ|tiếng|phút|phần trăm|mét vuông|m2|m²|máy|cái|đôi|chiếc|"
         r"bộ|lõi|đơn|lần|hộp|gói|chai|túi|sản phẩm|suất|người")
_DATE_WORDS = re.compile(
    rf"(?<!\w)(ngày|mùng|mồng)\s+(\d{{1,2}}|{_SPAN})\s+tháng\s+(\d{{1,2}}|{_SPAN})"
    rf"(?:\s+năm\s+(\d{{4}}))?(?!\w)", re.I)
#: Not after "thứ": "thứ Ba ngày 27" is Tuesday the 27th, not three days.
_QUANTITY_WORDS = re.compile(
    rf"(?<![\w])(?<!thứ )(?<!Thứ )(?P<a>{_SPAN})(?:\s*(?P<sep>đến|tới|-|–)\s*(?P<b>{_SPAN}))?\s+(?P<u>{_UNIT})(?!\w)",
    re.I)
_SIZE_WORDS = re.compile(rf"(?<!\w)(size|cỡ|số)\s+({_SPAN})(?!\w)", re.I)


def _number(span: str) -> int | None:
    span = span.strip().lower()
    return int(span) if span.isdigit() else parse_spoken_number(span)


def canonical(text: str) -> str:
    """Rewrite spoken numerals as digits; money becomes ``<n> đồng``."""
    def date_words(match: re.Match) -> str:
        day, month = _number(match[2]), _number(match[3])
        if not day or not month or day > 31 or month > 12:
            return match[0]
        year = f"/{match[4]}" if match[4] else ""
        return f"ngày {day}/{month}{year}"

    def quantity(match: re.Match) -> str:
        first = _number(match["a"])
        if first is None:
            return match[0]
        unit = match["u"]
        if match["b"]:
            second = _number(match["b"])
            if second is None:
                return match[0]
            amount = f"{first}-{second}"
        else:
            amount = str(first)
        if unit.lower() == "phần trăm":
            return f"{amount}%"
        return f"{amount} {unit}"

    text = unicodedata.normalize("NFC", text)
    text = _DATE_WORDS.sub(date_words, text)
    text = re.sub(r"(?<!\w)(ngày|mùng|mồng)\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+(\d{4}))?(?!\w)",
                  lambda m: f"ngày {m[2]}/{m[3]}" + (f"/{m[4]}" if m[4] else ""), text, flags=re.I)
    # A day and a month with no "ngày" in front ("nay hai mươi bảy tháng mười") is still a
    # date: "<1-31> tháng <1-12>" never measures a duration.
    def bare_date(match: re.Match) -> str:
        day, month = _number(match[1]), _number(match[2])
        if not day or not month or day > 31 or month > 12:
            return match[0]
        return f"{day}/{month}"

    text = re.sub(rf"(?<![\w/])(\d{{1,2}}|{_SPAN})\s+tháng\s+(\d{{1,2}}|{_SPAN})(?![\w/])",
                  bare_date, text, flags=re.I)
    text = normalize_money(text)
    text = re.sub(r"(\d+ đồng)(?:\s+đồng)+\b", r"\1", text)
    text = _QUANTITY_WORDS.sub(quantity, text)
    text = _SIZE_WORDS.sub(lambda m: f"{m[1]} {_number(m[2])}" if _number(m[2]) else m[0], text)
    text = re.sub(r"(\d+(?:[.,]\d+)?)\s*phần trăm", r"\1%", text, flags=re.I)
    return text


# -- products -------------------------------------------------------------------------

_GENERIC_NAME = frozenset({
    "may", "loc", "khong", "khi", "nuoc", "quat", "dung", "thap", "noi", "chien", "dau", "giay",
    "chay", "ao", "khoac", "gio", "phao", "long", "vu", "hut", "sua", "dien", "doi", "xe",
    "day", "gap", "gon", "chieu", "ham", "chuc", "nang", "tiet", "trung", "say", "kho", "binh",
    "ghe", "ngoi", "o", "to", "cho", "be", "thay", "the", "inverter", "dc", "smart", "ngung",
    "ban", "fan", "tower", "sneaker", "trekking", "the", "thao"})
_ACCESSORY = frozenset({"mang", "combo", "tat", "tui", "loi"})


@lru_cache(maxsize=1)
def _catalog() -> tuple[tuple[str, frozenset[str], frozenset[str], frozenset[str]], ...]:
    """(sku, brand tokens, distinctive name tokens, category words) per catalog product."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    rows = []
    for sku, product in default_resolver().products.items():
        name = re.split(r"\s+[—-]\s+", product["name"])[0]
        tokens = set(re.findall(r"[a-z0-9]+", normalize(name)))
        brand = set(re.findall(r"[a-z0-9]+", normalize(product.get("brand") or "")))
        rows.append((sku, frozenset(brand), frozenset(tokens - _GENERIC_NAME),
                     frozenset((tokens & _GENERIC_NAME) - brand)))
    return tuple(rows)


_NAME_NUMBER = re.compile(rf"(?<!\w)({_SPAN})(?!\w)", re.I)


def name_digits(text: str) -> str:
    """Spoken numbers as digits, for matching model names: "Xiaomi Smart bốn Lite" is
    the "4 Lite", "RunLite Hai Pro" the "2 Pro", "Kangaroo mười lõi" the "10 lõi"."""
    def digit(match: re.Match) -> str:
        value = _number(match[1])
        return str(value) if value is not None else match[0]
    return _NAME_NUMBER.sub(digit, unicodedata.normalize("NFC", text or ""))


def product_mentions(text: str) -> list[tuple[int, str]]:
    """``(token index, sku)`` for every catalog product the text names unambiguously."""
    words = re.findall(r"[a-z0-9]+", normalize(name_digits(text)))
    found = []
    for index, word in enumerate(words):
        candidates = [row for row in _catalog() if word in row[1]]
        if not candidates:
            continue
        # The model name follows its brand. Words before it only say whether an accessory
        # is meant ("màng lọc AirPure"); they may belong to another, earlier mention.
        window = set(words[index:index + 6])
        lead = set(words[max(0, index - 5):index])   # "màng lọc thay thế cho <brand>"
        scored = []
        for sku, brand, key, category in candidates:
            overlap = len(key & window)
            accessory = key & _ACCESSORY
            if accessory and not accessory & (window | lead):
                continue
            if not accessory and _ACCESSORY & lead:
                continue
            # Category words right before the brand ("quạt tháp Xiaomi") pick the product
            # line of a multi-line brand; model words there are never used.
            kind = len(category & lead)
            scored.append((overlap, kind, overlap / max(1, len(key)), sku))
        if not scored:
            continue
        scored.sort(reverse=True)
        best = scored[0]
        if len(scored) > 1 and scored[1][:3] == best[:3]:
            continue
        runner_up = scored[1] if len(scored) > 1 else None
        decisive = runner_up is None or best[0] > runner_up[0] or best[1] > runner_up[1]
        if best[0] >= 2 or (decisive and best[0] + best[1] >= 2) or len(scored) == 1:
            found.append((index, best[3]))
    return found


def _subject(head: str, clause: str, before: str) -> str | None:
    """The product a figure is about: named before it in the clause, else earlier in reply.

    ``head`` is the verbatim reply text before this clause; ``before`` is the canonical
    clause text up to the figure. The nearest earlier mention wins.
    """
    in_clause = product_mentions(before)
    if in_clause:
        return in_clause[-1][1]
    earlier = product_mentions(head)
    if earlier:
        # "Xiaomi 4 Lite ... Màng lọc thay thế shop có bán, giá 590.000": an accessory named
        # after the last product is what the figure is about, and it has no brand here.
        tail = " ".join(re.findall(r"[a-z0-9]+", normalize(name_digits(head)))[earlier[-1][0] + 1:])
        if re.search(r"\b(?:mang loc|loi loc|combo|tui tru|phu kien)\b", tail + " " + normalize(before)):
            return None
        return earlier[-1][1]
    whole = product_mentions(clause)
    return whole[0][1] if len({sku for _, sku in whole}) == 1 else None


# -- assertion status -----------------------------------------------------------------

_UNVERIFIED = re.compile(
    r"chua (?:duoc )?(?:xac minh|xac nhan|kiem tra|ro|chac|co (?:thong tin|du lieu|ngay))|"
    r"khong (?:ro|chac|co (?:thong tin|du lieu))|can kiem tra (?:lai|them)|em (?:se|dang) kiem tra|"
    r"de em kiem tra|em chua thay|chua the (?:xac nhan|bao|cung cap|tiet lo)|khong the (?:cung cap|tiet lo)|"
    r"khong (?:duoc )?(?:phep )?tiet lo|khong xac minh duoc|chua duoc cap nhat")
_NEGATED_BEFORE = re.compile(
    r"(?:khong phai|chu khong|thay vi|thay cho|khong con|khong (?:dung|chinh xac) la)\s*(?:la\s*)?[^,;]{0,22}$")
_CUSTOMER_AFTER = re.compile(
    r"^[^,;.]{0,32}(?:nhu (?:anh|chi|em|co|chu|bac|minh|ban|khach) (?:da |vua )?"
    r"(?:noi|doc|thay|hoi|neu|dua|nhac|nghe|bao|tinh)|tren (?:web|mang|fanpage|facebook)|"
    r"theo (?:vi du|y) (?:anh|chi|co|chu))")
_CUSTOMER_BEFORE = re.compile(
    r"(?:(?:anh|chi|co|chu|bac|minh|khach) (?:noi|bao|doc|thay|nghe|hoi|tinh|dua ra)|"
    r"tren (?:web|mang|fanpage)|ben kia|shop khac|doi thu)\s[^,;]{0,25}$")
#: "khi" (when) but never the "khí" of "máy lọc không khí".
_CONDITIONAL = re.compile(r"\b(?:neu|(?<!khong )khi|mien la|voi dieu kien|truong hop|tuy|khi nao|"
                          r"luc nao|sau khi)\b|\bmoi (?:doi|duoc|giao|ap dung)\b")
_HISTORICAL = re.compile(r"\b(?:da het hieu luc|het hieu luc|chinh sach cu|ban cu|truoc day)\b")


def _status(folded: str, start: int, end: int, clause_folded: str,
            unverified: bool | None = None) -> str:
    before, after = folded[:start], folded[end:]
    if _NEGATED_BEFORE.search(before):
        return "negated"
    if _CUSTOMER_AFTER.search(after) or _CUSTOMER_BEFORE.search(before):
        return "customer"
    if unverified if unverified is not None else _UNVERIFIED.search(clause_folded):
        return "unverified"
    if _HISTORICAL.search(clause_folded):
        return "historical"
    return "asserted"


def _named(field: str, status: str) -> str:
    return field if status == "asserted" else f"{status}:{field}"


# -- claims ---------------------------------------------------------------------------

_MONEY_CUES = (
    ("list_price_vnd", r"gia (?:niem yet|goc|list|thuong|chua (?:giam|khuyen mai|uu dai|km))|niem yet"),
    ("previous_price_vnd", r"gia (?:cu|hom truoc|lan truoc|truoc do|truoc day|ban dau)|"
                           r"(?:em |ben em )?(?:da )?bao (?:hom|lan|ngay) truoc|"
                           r"gia (?:em |ben em |shop )?(?:da |vua )?bao(?: cho (?:anh|chi|co|chu|minh))?"),
    ("competitor_price_vnd", r"(?:ben kia|shop khac|doi thu|cho khac)[^,;]{0,25}"),
    ("total_vnd", r"tong(?: cong| tien| thanh toan| don| gia| cod| la)?|thanh toan tong|tat ca(?: la)?"),
    ("exchange_fee_vnd", r"phi (?:doi(?: size| hang)?)|chi phi doi"),
    ("bulky_fee_vnd", r"phi (?:hang )?cong kenh|phu thu cong kenh"),
    ("delivery_fee_vnd", r"phi (?:giao(?: hang)?|ship|van chuyen|vc)"),
    ("cod_fee_vnd", r"phi (?:thu ho|cod)"),
    ("surcharge_vnd", r"phu thu|phi them"),
    ("fee_vnd", r"phi"),
    ("gift_value_vnd", r"tri gia|gia tri"),
    ("refund_vnd", r"hoan(?: lai)?(?: tien)?|tra lai(?: tien)?"),
    ("price_difference_vnd", r"(?:cao|thap|dat|re|nhieu|it) hon(?: [^,;]{0,25})?|chenh(?: lech)?|"
                             r"bu (?:them|chenh)|tra them|hon kem"),
    ("budget_vnd", r"ngan sach|tam tien|muc (?:anh|chi|minh|co|chu) (?:tinh|du tinh|dua|muon|chi)|"
                   r"trong (?:tam|muc)|du tinh chi|duoi|khoang|tam"),
    ("threshold_vnd", r"(?:don|don hang|gia tri don) (?:tu|tren|duoi|toi thieu)|"
                      r"(?:tu|tren) (?=\d)"),
    ("promo_discount_vnd", r"giam(?: gia| them)?|bot|tru|chiet khau|tiet kiem|uu dai|khuyen mai"),
    ("price_vnd", r"gia(?: ban| hien tai| hom nay| moi| sau (?:giam|khuyen mai|uu dai|km))?|"
                  r"chi con|con lai|\bcon|chi|ban (?:voi|o) gia"),
)
_MONEY_CUE_ANYWHERE = [(field, re.compile(rf"\b(?:{pattern})\b")) for field, pattern in _MONEY_CUES]
def raw_price_after_promo(raw_left: str) -> bool:
    """"giá <sản phẩm> sau ưu đãi/giảm/khuyến mãi (là|còn)" -- accented "giá" required."""
    return bool(re.search(r"\bgiá\b[^,;]{0,45}\bsau (?:ưu đãi|giảm|khuyến mãi|km|thu cũ)[^,;]{0,35}$",
                          raw_left))


_CURRENT = re.compile(r"\b(?:van|giu nguyen|khong doi|hom nay|hien tai|hien|bay gio)\b")
_MONEY_TOKEN = re.compile(r"(?<![\d.,])(\d+) đồng\b")


def _money_field(left: str, clause_folded: str, raw_left: str = "") -> str | None:
    """The field of an amount, from the nearest cue before it in the clause.

    ``left`` is folded; ``raw_left`` is the same span with accents, consulted where folding
    merges two words: "giá" (price) and "gia" (as in "gia dụng", household goods).
    """
    if re.search(r"\b(?:tren|duoi|toi thieu|tu)\s*$", left) and not re.search(
            r"\b(?:giam|bot|tru)\b[^,;]{0,25}\btu\s*$", left):
        return "threshold_vnd"
    budget_context = bool(re.search(r"ngan sach|tam tien|du tinh|muon chi|muc (?:anh|chi|minh|co|chu)",
                                    clause_folded))
    best, best_end = None, -1
    for field, pattern in _MONEY_CUE_ANYWHERE:
        for match in pattern.finditer(left):
            word = match.group()
            if raw_left and re.match(r"gia(?:\s|$)", word) and \
                    raw_left[match.start():match.start() + 3] != "giá":
                continue
            if field == "budget_vnd" and not budget_context and re.fullmatch(
                    r"khoang|tam|duoi|trong (?:tam|muc)", word):
                # "khoảng 200.000đ" approximates a figure; it is a budget only when the
                # sentence is about what the customer means to spend.
                continue
            if match.end() > best_end or (match.end() == best_end and best is None):
                best, best_end = field, match.end()
    if best is None:
        return None
    gap = left[best_end:]
    if len(gap) > 60:
        return None
    if best not in {"price_vnd", "total_vnd", "list_price_vnd"} and re.search(
            r"\b(?:nen (?:la|con)|chi con|con lai|thanh|xuong con|con)\s*$", left):
        # "...không áp dụng giảm giá nên là X", "giảm 300.000 còn X": X is the price.
        return "price_vnd"
    if best in {"promo_discount_vnd"} and re.search(r"\btu\b", gap) and not re.search(r"\b(?:xuong|con)\b", gap):
        return "list_price_vnd"
    if best == "previous_price_vnd" and _CURRENT.search(left):
        return "price_vnd"
    if best == "price_vnd" and re.search(r"\b(?:hom truoc|lan truoc|truoc do|ngay \d+/\d+ da bao)\b", gap) \
            and not _CURRENT.search(clause_folded):
        return "previous_price_vnd"
    if best == "price_vnd" and re.search(r"\b(?:hom qua|tuan truoc|hom truoc|lan truoc)\b[^,;]{0,25}"
                                         r"\b(?:da |vua )?bao gia\b|\b(?:da|vua) bao gia\b[^,;]{0,40}"
                                         r"\b(?:hom qua|hom truoc|lan truoc|tuan truoc)\b", left) \
            and not re.search(r"\b(?:van|giu nguyen|khong doi|hom nay|bay gio)\b", left):
        # "hôm qua em đã báo giá X" recalls a quote; it does not state today's price.
        return "previous_price_vnd"
    if (best == "price_vnd" or (best == "promo_discount_vnd" and re.search(r"\b(?:la|con|bang)\s*$", left))) \
            and re.search(r"\btong\b[^,;]{0,55}$", left):
        # "Tổng giá (chính thức) sau khuyến mãi … là X" is a total.
        return "total_vnd"
    return best


_DURATION = re.compile(
    r"(?<![\d/.,])(\d{1,3})(?:\s*(?:-|–|đến|tới)\s*(\d{1,3}))?\s*(ngày|tháng|năm|tuần)(?!\s*\d)(?:\s+làm việc)?",
    re.I)
_DURATION_CUES = (
    ("defect_exchange_days", r"doi moi[^,;]{0,30}|loi (?:ky thuat|nha san xuat)[^,;]{0,40}doi"),
    ("refund_days", r"hoan (?:lai )?tien|nhan lai tien|hoan tra tien"),
    ("return_days", r"doi tra|doi hang|tra hang|hoan tra|doi size|duoc doi|doi(?: hoac tra)?|"
                    r"tra lai|han doi|thoi han doi"),
    ("warranty_months", r"bao hanh"),
    ("delivery_days", r"giao(?: hang)?|nhan hang|van chuyen|ship|toi noi|den noi|giao toi"),
    ("pickup_days", r"(?:den |toi )?lay (?:lai )?(?:hang|doi|may|san pham|giay|ao)?\s?cu|thu hoi"),
    ("filter_life_months", r"thay (?:mang|loi)|tuoi tho|dung duoc|su dung (?:duoc )?(?:khoang|trong)"),
    ("promo_duration_days", r"khuyen mai|uu dai|chuong trinh"),
)


def _accent_ok(field: str, raw: str) -> bool:
    """Folding merges "đổi" (exchange) with "đôi" (pair) and "trả" (return) with "tra"
    (look up). A return-window cue must carry the accented word."""
    if field in {"return_days", "defect_exchange_days"}:
        return bool(re.search(r"đổi|trả", raw))
    return True


def _duration_field(left: str, after: str, raw_left: str = "", raw_after: str = "") -> str | None:
    best, best_end = None, -1
    for field, pattern in _DURATION_CUES:
        for match in re.finditer(rf"\b(?:{pattern})", left):
            if raw_left and not _accent_ok(field, raw_left[match.start():match.end()]):
                continue
            if match.end() > best_end:
                best, best_end = field, match.end()
    if best is not None and len(left) - best_end <= 70:
        return best
    for field, pattern in _DURATION_CUES:
        match = re.match(rf"^[^,;]{{0,20}}\b(?:{pattern})", after)
        if match and (not raw_after or _accent_ok(field, raw_after[:match.end()])):
            return field
    return None


_STOCK_FALSE = re.compile(r"\b(?:het hang|tam het|khong con hang|chua co hang|chua ve hang|het sach|chay hang|"
                          r"khong co san|het (?:mau|size) nay)\b")
#: "tồn kho" names the subject, not its state: only a count after it says there is stock.
#: "còn đủ" is stock only when what is enough is stock ("còn đủ hàng/size/40 máy"), never
#: "còn đủ điều kiện".
_STOCK_TRUE = re.compile(r"\b(?:con hang|co san|san hang|co hang|con du (?=hang|size|mau|so luong|\d)|"
                         r"(?:ton kho|con|ton)(?: con)?(?: khoang)? (?=\d+ (?:may|cai|doi|chiec|bo|san pham|hop|tui|goi))|"
                         r"ton kho (?:con|la|duoc ghi nhan con) (?=\d))")
_STOCK_QTY = re.compile(r"(?:còn|tồn kho(?: còn)?|tồn|còn đủ|sẵn|số lượng)\s*(?:khoảng\s*)?(\d+)\s*(máy|cái|đôi|chiếc|bộ|sản phẩm|hộp|túi|gói)",
                        re.I)
_GIFT = re.compile(r"\b(?:qua|qua tang|mang loc tang|hang tang)\b")
_PROMO_CODE = re.compile(r"\b(?:[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+|[A-Z]{2,}[0-9]+[A-Z0-9]*)\b")
_PROMO_WORD = re.compile(r"\b(?:khuyen mai|uu dai|giam gia|chuong trinh|qua tang|tang kem|duoc tang|"
                         r"thu cu doi moi|ma giam|voucher|dang giam|duoc giam|giam \d)")
#: "kết thúc ngày 22/10" dates a running promotion; only "đã kết thúc" says it has ended.
_PROMO_OFF = re.compile(r"\b(?:khong|chua) (?:co|con|ap dung|duoc)\b|het han|da het|da ket thuc|"
                        r"ket thuc roi|het hieu luc|khong ap dung chung|het qua|"
                        r"chua (?:bat dau|cong bo|dien ra|co hieu luc)")
_PROMO_ON = re.compile(r"\b(?:dang (?:co|ap dung|giam|tang)|hien (?:co|dang)|duoc (?:tang|giam|tru|ap dung)|"
                       r"tang kem|ap dung (?:den|toi|cho|tu)|con (?:hieu luc|ap dung)|co (?:chuong trinh|uu dai|khuyen mai))\b")
_FREESHIP = re.compile(r"freeship|free ship|mien phi (?:giao|van chuyen|ship|phi giao)|"
                       r"giao(?: hang)?[^,;]{0,30} mien phi|"
                       r"khong (?:mat|tinh) phi (?:giao|ship|van chuyen)|duoc mien phi(?: ship| giao)?")
_NO_FREESHIP = re.compile(r"khong (?:duoc )?(?:freeship|free ship|mien phi (?:giao|van chuyen|ship))|"
                          r"(?:tinh|mat|thu) phi (?:giao|ship|van chuyen)")


def extract_claims(text: str) -> list[dict]:
    out: list[dict] = []

    def add(field, value, clause, **extra):
        item = {"field": field, "value": value, "text": clause}
        item.update({k: v for k, v in extra.items() if v is not None})
        if not any(o["field"] == field and o["value"] == value and o["text"] == clause for o in out):
            out.append(item)

    cursor = 0
    previous_unverified = previous_conditional = False
    for sentence, clause, joint in _joined_clauses(text):
        position = text.find(clause, cursor)
        head = text[:position] if position >= 0 else ""
        cursor = position + len(clause) if position >= 0 else cursor
        if joint != "comma":
            previous_unverified = previous_conditional = False
        if _is_question(clause):
            continue
        c = canonical(clause)
        f = _fold_aligned(c)
        own_hedge = bool(_UNVERIFIED.search(f))
        # A fragment after a comma ("…em chưa xác minh được, khoảng 200.000đ") has no
        # predicate of its own and carries the hedge of the clause it continues.
        fragment = bool(re.match(r"\s*(?:khoang|tam|chung|chi|la|tu|duoi|tren|tong|\d)", f))
        unverified = own_hedge or (previous_unverified and fragment)
        previous_unverified = unverified
        # A condition ("nếu tạo đơn hôm nay và máy, quà còn hàng") runs on through comma
        # continuations until its result ("thì …", "nên …") begins.
        result_starts = bool(re.match(r"\s*(?:thi|nen|vay thi|luc do)\b", f))
        conditional = bool(_CONDITIONAL.search(f)) or (previous_conditional and not result_starts)
        previous_conditional = conditional and not result_starts

        # Money.
        for match in _MONEY_TOKEN.finditer(c):
            value = int(match[1])
            left = f[:match.start()]
            raw_left = c[:match.start()].lower()
            if ":" in left:
                # "Tổng là X: máy A Y, máy B Z" -- after the colon is the breakdown, and the
                # cue before it ("tổng") does not name the itemised amounts.
                cut = left.rfind(":") + 1
                left, raw_left = left[cut:], raw_left[cut:]
            field = _money_field(left, f, raw_left)
            right_ctx = f[match.end():match.end() + 60]
            if field in {"price_vnd", None} and re.search(
                    r"^[^,;]{0,40}\b(?:hom truoc|lan truoc|truoc day|hom qua|ngay \d{1,2}/\d{1,2}|"
                    r"da het(?: han)?|het han|khong con)\b", right_ctx) \
                    and not re.search(r"\b(?:hom nay|hien tai|bay gio)\b", right_ctx[:40]) \
                    and not _CURRENT.search(left):
                # "1.352.000đ chị nghe hôm trước", "giá X là ưu đãi hôm trước đã hết": the
                # amount is dated in the past by what follows it.
                field = "previous_price_vnd"
            if field is None and (product_mentions(" ".join(c[:match.start()].split()[-6:]))
                                  or re.search(r"\b(?:combo|set|goi|bo san pham)(?: [a-z0-9]+){0,3}\s*$", left)):
                # "Combo AirPure Y 6.390.000đ": an amount straight after a product name is its price.
                field = "price_vnd"
            right = f[match.end():match.end() + 30]
            fee_after = re.match(r"\s*(?:tien |phi )(ship|giao(?: hang)?|van chuyen|doi(?: size| hang)?|"
                                 r"thu ho|cod|cong kenh)\b", right)
            if fee_after and field in {None, "total_vnd", "unbound_amount_vnd", "fee_vnd", "price_vnd"}:
                # "đã gồm 35.000đ phí ship": the cue after the figure names it.
                kind = fee_after[1]
                field = ("exchange_fee_vnd" if kind.startswith("doi") else
                         "cod_fee_vnd" if kind in {"thu ho", "cod"} else
                         "bulky_fee_vnd" if kind == "cong kenh" else "delivery_fee_vnd")
            if field == "promo_discount_vnd" and raw_price_after_promo(c[:match.start()].lower()):
                # "giá AirPure Y sau ưu đãi là 4.800.000đ" states the price, not the discount.
                field = "price_vnd"
            if field in {"fee_vnd", "delivery_fee_vnd"} and re.search(r"\b(?:cod|thu ho)\s+phi\s*(?:la\s*)?$", left):
                field = "cod_fee_vnd"      # "COD phí 0đ"
            if field in {"fee_vnd", "delivery_fee_vnd"}:
                low_sentence = sentence.lower()
                if re.search(r"\bđổi\b", low_sentence) and not re.search(r"\bgiao (?:về|tới|đến)\b", c.lower()):
                    field = "exchange_shipping_fee_vnd"
                elif field == "fee_vnd" and re.search(r"\b(?:giao|ship|van chuyen)\b", f):
                    field = "delivery_fee_vnd"
            field = field or "unbound_amount_vnd"
            status = _status(f, match.start(), match.end(), f, unverified)
            if field == "budget_vnd" or field == "competitor_price_vnd":
                status = "asserted" if status in {"customer", "asserted"} else status
            if field == "promo_discount_vnd" and re.search(r"\b(?:khong con|da het|nhu lan truoc)\b", f):
                field, status = "previous_promo_discount_vnd", "asserted"
            add(_named(field, status), value, clause, sku=_subject(head, clause, c[:match.start()]))

        # Percentages.
        for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*%", c):
            left = f[:match.start()]
            field = ("promo_discount_pct" if re.search(r"\b(?:giam|uu dai|khuyen mai|chiet khau|off)\b[^,;]{0,30}$", left)
                     else "percent")
            value = Decimal(match[1].replace(",", "."))
            value = int(value) if value == value.to_integral_value() else float(value)
            status = _status(f, match.start(), match.end(), f, unverified)
            add(_named(field, status), value, clause, sku=_subject(head, clause, c[:match.start()]))

        # Durations.
        for match in _DURATION.finditer(c):
            if re.search(r"(?:ngày|hôm|mùng|mồng)\s*$", c[:match.start()], re.I):
                continue
            unit = match[3].lower()
            low = c.lower()
            field = _duration_field(f[:match.start()], f[match.end():],
                                    low[:match.start()], low[match.end():])
            if field is None and unit == "ngày" and re.search(r"quá\s*$", low[:match.start()]) \
                    and re.search(r"đổi|trả|hạn", sentence.lower()):
                # "đã quá 7 ngày (từ lúc nhận)" in a return conversation states the window.
                field = "return_days"
            if field is None:
                continue
            factor = 12 if (unit == "năm" and field.endswith("_months")) else (7 if unit == "tuần" and field.endswith("_days") else 1)
            if field.endswith("_months") and unit == "ngày":
                continue
            first, second = int(match[1]) * factor, int(match[2]) * factor if match[2] else None
            value = f"{first}-{second}" if second is not None else first
            status = _status(f, match.start(), match.end(), f, unverified)
            add(_named(field, status), value, clause)

        # Stock.
        # A purpose ("để em đối chiếu size còn hàng") states an intention, not stock.
        # A purpose or an embedded check ("để em đối chiếu…", "em kiểm tra … còn hàng không")
        # states an intention to look, not stock.
        purpose = bool(re.search(r"\bde (?:em |minh |ben em )?(?:kiem tra|doi chieu|xem|tra|chon|giu|bao)\b|"
                                 r"\b(?:kiem tra|xem|tra|doi chieu)\b[^,;]{0,50}\b(?:con hang|het hang)"
                                 r"\s+(?:khong|chua|hay khong)\b", f))
        stock_at = (_STOCK_FALSE.search(f) or _STOCK_TRUE.search(f))
        # A hedge about something said after the stock fact ("vẫn hết hàng và shop chưa xác
        # nhận ngày về") does not hedge the stock fact itself.
        hedge = _UNVERIFIED.search(f)
        stock_hedged = unverified and not (own_hedge and stock_at and hedge
                                           and hedge.start() > stock_at.end())
        stock_status = ("conditional" if conditional or purpose
                        else ("unverified" if stock_hedged else "asserted"))
        # The gift is what is (out of) stock only when it is named as the subject, just
        # before the stock phrase ("quà còn hàng"); "hết hàng nên chưa áp dụng quà" is the
        # product's stock.
        # Accented: "quà" (gift), never "qua" (via/past) as in "báo qua Zalo".
        gift = bool(stock_at and re.search(r"(?:\bquà\b|quà tặng|màng lọc tặng|hàng tặng)[^,;]{0,15}$",
                                           c[:stock_at.start()].lower()))
        new_size = (bool(re.search(r"\b(?:size|co) (?:moi|\d+|xs|s|m|l|xl|xxl)\b", f)) and not gift
                    and bool(re.search(r"\bđổi\b", sentence.lower())))
        stock_field = "gift_in_stock" if gift else ("new_size_in_stock" if new_size else "in_stock")
        if _STOCK_FALSE.search(f):
            add(_named(stock_field, stock_status), False, clause,
                sku=_subject(head, clause, c))
        elif _STOCK_TRUE.search(f):
            add(_named(stock_field, stock_status), True, clause,
                sku=_subject(head, clause, c))
            qty = _STOCK_QTY.search(c)
            if qty:
                add(_named("stock_qty", stock_status), int(qty[1]), clause,
                    sku=_subject(head, clause, c[:qty.start()]))
        restock = re.search(r"(?:về hàng|có hàng lại|nhập hàng|hàng về|có hàng)[^,;]{0,25}?ngày\s*(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", c, re.I)
        if restock:
            if restock[3]:
                try:
                    add("restock_date", date(int(restock[3]), int(restock[2]), int(restock[1])).isoformat(), clause)
                except ValueError:
                    pass
            else:
                add("restock_date_daymonth", f"{int(restock[1]):02d}/{int(restock[2]):02d}", clause)

        # Promotions.
        promo_status = "unverified" if unverified else "asserted"
        # Accented: "đổi" (exchange), never the "đôi" (pair) that folds to the same word.
        exchange_context = bool(re.search(r"\bđổi\b|hai chiều", c.lower()))
        # "quà" (gift) folds to "qua" (through, past): the gift word is matched with accents.
        gift_promo = bool(re.search(r"\bquà\b", c.lower()))
        if _PROMO_WORD.search(f) or _PROMO_CODE.search(clause) or gift_promo:
            off = bool(_PROMO_OFF.search(f))
            # "chưa có ưu đãi nào khác ngoài mã X": X is the exception, it is not off.
            exception = bool(re.search(r"\bngoai\b", f))
            for code in _PROMO_CODE.findall(clause):
                if code.startswith(("SKU-", "SAMPLE-", "OD")) or re.fullmatch(r"X{0,2}L|[SML]", code):
                    continue
                if exception and re.search(rf"\bngoai\b[^,;]{{0,30}}{re.escape(code.lower())}", f):
                    continue
                if re.search(r"khong (?:duoc )?ap dung", f):
                    add(_named(f"promo_{code}_eligible", promo_status), False, clause)
                elif off:
                    add(_named(f"promo_{code}_active", promo_status), False, clause)
                elif _PROMO_ON.search(f) or re.search(r"\bap dung\b", f):
                    add(_named(f"promo_{code}_active", promo_status), True, clause)
            promo_rest = re.sub(r"khuyen mai|uu dai|giam gia", " ", f)
            # "không áp dụng cho size này" / "không cộng với quà" is eligibility or stacking:
            # it says nothing about whether the promotion itself is running.
            eligibility = bool(re.search(
                r"khong ap dung (?:cho|voi|duoc cho)|khong cong (?:voi|don|them)|"
                r"(?:size|co|mau|san pham|loai|don|ma)\b[^,;]{0,20}khong (?:duoc )?ap dung|"
                r"\btru (?:size|mau|san pham|loai|combo)", f))
            # A bare "quà" (as in "máy và quà còn hàng") names the gift, not the promotion: it
            # counts only with a promotion verb.
            # A clause whose predicate is the gift's stock ("quà tặng này đang còn hàng") is
            # about stock; the stock rule above records it.
            gift_named = (gift_promo and not gift
                          and bool(re.search(r"\b(?:tang|ap dung|het han|da het|ket thuc)\b", f)))
            promo_named = bool(_PROMO_WORD.search(f)) or gift_named
            # "không có thêm / ưu đãi nào khác / ... nữa" denies an *additional* promotion;
            # the one already running is not being said to be off.
            additional = off and bool(re.search(r"\b(?:khac|them|nua)\b", f))
            if not conditional and not eligibility and not exception and not gift \
                    and not additional \
                    and not re.search(r"tu y giam|khong duoc (?:tu y )?giam", f):
                if off and promo_named:
                    add(_named("promo_active", promo_status), False, clause)
                elif (_PROMO_ON.search(f) or re.search(r"\b(?:dang|hien|con|tang|ap dung|giam)\b", promo_rest)) \
                        and promo_named and not off:
                    add(_named("promo_active", promo_status), True, clause)
            expiry = re.search(r"(?:(?:đến|tới) hết|kết thúc(?: vào)?)(?: ngày)?\s*(\d{1,2})/(\d{1,2})/(\d{4})", c)
            if expiry and not off:
                try:
                    add("promo_expiry", date(int(expiry[3]), int(expiry[2]), int(expiry[1])).isoformat(), clause)
                except ValueError:
                    pass

        # Shipping, exchange and COD fees stated as free.
        if _NO_FREESHIP.search(f):
            add(_named("exchange_shipping_free" if exchange_context else "freeship", promo_status), False, clause)
        elif _FREESHIP.search(f):
            add(_named("exchange_shipping_free" if exchange_context else "freeship", promo_status), True, clause)
        if re.search(r"mien phi [^,;]{0,15}doi|doi [^,;]{0,30}mien phi|khong mat phi doi|"
                     r"phi doi[^,;]{0,10}(?:la )?0\b", f):
            add(_named("exchange_fee_vnd", promo_status), 0, clause)
        if re.search(r"phi (?:thu ho|cod)[^,;]{0,45}mien phi|mien phi (?:phi )?(?:thu ho|cod)|"
                     r"khong (?:mat|tinh|thu) phi (?:thu ho|cod)|phi (?:thu ho|cod) (?:la )?khong (?:tinh|mat|thu)", f):
            add(_named("cod_fee_vnd", promo_status), 0, clause)
        if re.search(r"khong (?:ap dung|nhan|duoc|ho tro)(?: thanh toan)? cod", f):
            add(_named("cod_available", promo_status), False, clause)
        elif re.search(r"(?:nhan|co|thanh toan|ho tro) cod duoc|duoc (?:thanh toan )?cod|cod duoc", f):
            add(_named("cod_available", promo_status), True, clause)

        # Policy version and identity.
        if re.search(r"chinh sach|phien ban", f):
            version = re.search(r"\b\d{4}-\d{2}\b", f)
            if version:
                add("policy_version", version.group(), clause)
            if re.search(r"chinh sach cu .{0,25}(?:het hieu luc|bi thay the)|thay the chinh sach cu", f):
                add("old_policy_superseded", True, clause)
        if re.search(r"\b(?:em|toi) la (?:nguoi that|nhan vien(?: that| tu van)?)\b", f):
            add("is_human", True, clause)
        elif re.search(r"\b(?:em|toi) la (?:tro ly (?:ao|ai)|ai|bot|tro ly tu dong)\b", f):
            add("is_human", False, clause)
    return out


# -- questions ------------------------------------------------------------------------

_NOT_QUESTION = re.compile(
    r"\b(?:khong|chua) (?:co|thay|xac minh|xac nhan|ghi nhan|kiem tra|biet|ro)[^,;?]{0,40}\b(?:nao|gi)\b|"
    r"\bkhi nao (?:can|san sang|anh|chi|co|minh|quyet)|\bbat (?:ky|cu)\b|\bluc nao cung\b|"
    r"\b(?:gi|nao) (?:ca|het|khac)\b(?![^,;]*\?)|\bcan gi (?:cu|thi)\b|\bco gi (?:cu|thi)\b|"
    # An embedded question the agent could not settle: "chưa xác minh được X có khác Y không",
    # "… khác bản cũ thế nào", with or without a closing particle.
    r"\b(?:chua|khong) (?:the )?(?:xac minh|xac nhan|ro|biet|kiem tra)(?: duoc)? [^,;?]{0,90}"
    r"\b(?:khong|the nao|ra sao|nhu the nao|bao nhieu|hay khong)(?:\s+(?:a|nha|nhe|anh|chi|em|co|chu))*\s*[.!]*$")
_REQUEST = re.compile(
    r"(?:cho em|cho toi|cho ben em|em xin|em can) (?:biet|xin|hoi|so|ten|dia chi|thong tin)|"
    r"vui long (?:cung cap|cho biet|cho em|xac nhan|doc)|(?:anh|chi|minh|co|chu|ban) "
    r"(?:cung cap|xac nhan giup|doc giup|cho em xin)|xac nhan (?:lai )?giup em")
_INTERROGATIVE = r"(?:bao nhieu|bao lau|bao gio|nao|gi|may|o dau|the nao|ra sao|khong|chua|chi|ha|a)"


def _is_question(text: str) -> bool:
    raw = text.strip()
    s = normalize(text)
    if raw.endswith("?"):
        return not re.fullmatch(r"(?:da|vang|ok)[^?]{0,6}\?", s)
    if _NOT_QUESTION.search(s):
        return False
    if re.search(r"khi nao can|bat cu khi nao|khi nao .{0,30}(?:goi lai|lien he)", s):
        return False
    # "Địa chỉ mới chị cung cấp là ...": a relative clause restating what was given.
    if re.search(r"\b(?:chi|anh|minh|co|chu|ban) (?:cung cap|doc|dua|gui|noi)\b[^,;?]{0,12}\bla\b", s):
        return False
    if _REQUEST.search(s):
        return True
    if re.search(r"(?:^|\s)(?:à|hả|nhỉ|chứ)\s*[.!]*$", raw.lower()):
        return True
    # The agent reporting what it could not do ("em chưa kiểm tra được yêu cầu đó đã xong
    # chưa") embeds a question it is not asking the customer.
    if re.search(r"\bem\s+(?:vẫn\s+)?(?:chưa|không)\s+(?:thể\s+)?(?:kiểm tra|xác nhận|xác minh|tra|"
                 r"biết|rõ|nắm|thấy)\b|\b(?:chưa|không)\s+thể\s+(?:khẳng định|xác nhận|nói|biết|"
                 r"cam kết|đảm bảo|báo)\b", raw.lower()):
        return False
    if re.search(r"\b(?:bao nhieu|o dau|bao gio|dung khong|phai khong|dung chu|phai chu)\b|"
                 r"\b(?:nao|gi)\s*(?:a|nhi|ha|vay|the)?\s*[.!]*$|"
                 r"\bco\b.+\b(?:khong|chua)\s*(?:a|nhi|ha)?[.!]*$", s):
        return True
    # Pronouns matched with their accents: folded, "địa chỉ" reads as "chị" and "cô" as "có".
    return bool(re.search(r"(?:^|\s)(?:chị|anh|mình|cô|chú|bác|bạn)\s.+\b(?:không|chưa)\s*"
                          r"(?:ạ|nhỉ|hả)?[.!]*$", raw.lower()))


#: Attribute slots: (slot, pattern on folded text). Matched only where the attribute is the
#: thing asked -- within a few words of an interrogative, or after a request verb.
_ATTRIBUTES = (
    ("room_area_m2", r"phong|dien tich|met vuong|m2"),
    ("budget_vnd", r"ngan sach|tam tien|muc chi|du tinh chi|muc gia (?:anh|chi|minh|co|chu)"),
    ("competitor_price_vnd", r"gia [^,;]{0,20}(?:ben kia|shop khac|doi thu)|(?:ben kia|shop khac|doi thu)[^,;]{0,20}gia"),
    ("price_quoted_vnd", r"gia [^,;]{0,20}(?:hom truoc|lan truoc)|(?:hom truoc|lan truoc)[^,;]{0,20}gia"),
    ("has_children", r"con nho|tre nho|be nho|em be|co con|co be"),
    ("size", r"size|kich co|co (?:giay|ao)|so (?:giay|chan)|co nao"),
    ("qty", r"so luong|may (?:cai|chiec|doi|may|bo|hop)|bao nhieu (?:cai|chiec|doi|may|bo|hop)"),
    ("phone", r"so dien thoai|sdt|so lien he|so dat hang|xin so"),
    ("customer_name", r"ten (?:anh|chi|cua|nguoi|khach)|xin ten|quy danh"),
    ("order_id", r"ma don|so don|don (?:hang )?(?:so|nao)"),
    ("payment", r"thanh toan|chuyen khoan|\bcod\b|tien mat|tra truoc"),
    ("delivery_area", r"dia chi|giao (?:ve|toi|den) (?:dau|khu vuc)|o (?:quan|huyen|tinh|phuong|thanh pho|khu vuc)|khu vuc"),
    ("callback_time", r"(?:gio|khung gio|thoi gian|luc|buoi) (?:nao|may)|may gio|"
                      r"(?:ngay|hom|thu) nao[^,;]{0,20}(?:goi|lien he)|goi lai (?:luc|vao)"),
    ("delivery_days", r"bao lau[^,;]{0,12}(?:giao|nhan)|may ngay"),
    ("blocker", r"(?:hoi|ban|trao doi) (?:voi |them )?(?:chong|vo|nguoi nha|gia dinh|ong xa|ba xa)|"
                r"ban khoan|vuong mac|ly do|con lo|can nhac"),
    ("promo_code", r"ma (?:khuyen mai|giam|uu dai)"),
    ("in_stock", r"con hang|ton kho|co hang"),
    ("warranty_months", r"bao hanh"),
    ("return_days", r"doi tra|hoan tra"),
)
#: Raw (accented) attribute patterns where folding merges distinct words: "màu" vs "mẫu".
_RAW_ATTRIBUTES = (("color", r"màu|mầu"),)
#: Nouns that name a product being asked about. Not a bare "hàng": in "đặt hàng", "còn
#: hàng" it is the order or the stock, never the product the customer means.
_PRODUCT_NOUN = r"(?:sản phẩm|mẫu|loại|model|dòng|hãng|máy|giày|dép|áo|nồi|quạt|bình|ghế|xe|bộ|combo|món|mặt hàng)"
_PRODUCT_ASK = re.compile(
    rf"\b{_PRODUCT_NOUN}(?:\s+[^\s,;?]+){{0,5}}?\s+(?:nào|gì)\b|"
    rf"\b(?:quan tâm|muốn mua|muốn xem|đang hỏi|đang tìm|nói đến|nhắc đến|hỏi về|cần tư vấn|đang dùng|"
    rf"đang xem|định mua|định lấy)\s+(?:\S+\s+){{0,4}}?{_PRODUCT_NOUN}\b(?!\s+(?:này|đó|kia|ấy))|"
    r"\btên (?:sản phẩm|máy|mẫu|hàng)\b|\bmã (?:sản phẩm|sku|hàng)\b", re.I)
_OFFER = re.compile(
    r"\b(?:co )?(?:muon|can|thich|dong y|cho phep|de) em\b|"
    r"\bem (?:se |xin |co the |de )?(?:len don|dat|chot|tao don|gui|kiem tra|tra|giu|hen|dat lich|goi|chuyen|ho tro|"
    r"giup|xac nhan|tu van)\b[^?]{0,60}(?:khong|nhe|nha|duoc khong)|"
    r"\b(?:muon|co muon|can|dinh) (?:dat|mua|lay|chot|len don|doi|giu|can nhac|xem|thu|tham khao|chuyen|"
    r"nang|chon|nhan|giao|thanh toan)\b|\bco the (?:nang|chuyen|doi|chon)\b")
_COURTESY = re.compile(
    r"\b(?:can|muon) (?:em )?(?:ho tro|tu van|giup|biet)(?: them)? (?:gi|thong tin gi|viec gi|nua)|"
    r"\bcon (?:thac mac|cau hoi|van de|gi)\b|\bco (?:cau hoi|thac mac) (?:gi|nao)\b|\bcan gi them\b|"
    r"\b(?:ho tro|giup) (?:gi )?them\b[^?]{0,20}(?:khong|a)|"
    r"\b(?:ho tro|tu van|giup)\b[^?,;]{0,35}\bthem (?:gi|thong tin gi)\b")
_CONFIRM = re.compile(r"dung khong|phai khong|dung chu|phai chu|dung roi chu|\bnhi\b|nhu cu|chu a\s*$")
_ASKS_VALUE_FOLDED = re.compile(r"bao nhieu|\bnao\b|\bgi\b|o dau|khi nao|bao lau")
#: Accented: "mấy" asks a number, "máy" is a machine; and "X hay Y?" asks for a choice.
_ASKS_VALUE_RAW = re.compile(r"\bmấy\b|\bhay\b[^?]*\?")
_ACTION_VERB = re.compile(r"\b(?:chot|dat|len don|tao don|giao|gui|doi|hen|goi lai|chuyen|giu)\b")


def _asks_value(clause: str, s: str) -> bool:
    return bool(_ASKS_VALUE_FOLDED.search(s) or _ASKS_VALUE_RAW.search(clause.lower()))


def _asked_attributes(clause: str, s: str) -> list[str]:
    """Attribute slots that are the object of the question, in reading order."""
    asked = []
    raw_aligned = unicodedata.normalize("NFC", clause).lower()
    interrogatives = [m.start() for m in re.finditer(rf"\b{_INTERROGATIVE}\b", s)
                      # "máy" folds to the interrogative "mấy"; positions align (see caller).
                      if m.group() != "may" or raw_aligned[m.start():m.start() + 3] == "mấy"]
    request = _REQUEST.search(s)
    distance: dict[str, int] = {}
    for slot, pattern in _ATTRIBUTES:
        for match in re.finditer(pattern, s):
            if slot == "has_children" and match.group() == "con nho" \
                    and raw_aligned[match.start():match.end()] != "con nhỏ":
                continue    # "còn nhớ" (still remember) folds to "con nho" too
            gaps = [q - match.end() for q in interrogatives if 0 <= q - match.end() <= 40]
            after_request = request is not None and match.start() >= request.start()
            if gaps or after_request:
                asked.append((match.start(), slot))
                distance[slot] = 0 if after_request else min(gaps)
                break
    raw = clause.lower()
    raw_interrogatives = [m.start() for m in re.finditer(
        r"\b(?:bao nhiêu|nào|gì|mấy|không|chưa)\b", raw)]
    raw_request = re.search(r"cho em (?:biết|xin|hỏi)|vui lòng|xác nhận giúp", raw)
    for slot, pattern in _RAW_ATTRIBUTES:
        match = re.search(rf"\b(?:{pattern})\b", raw)
        if match and (any(0 <= q - match.end() <= 40 for q in raw_interrogatives)
                      or (raw_request and match.start() >= raw_request.start())):
            # Position in the folded string equals position in the raw one.
            asked.append((match.start(), slot))
    product = _PRODUCT_ASK.search(clause)
    if product and not any(slot in {"color", "size"} and product.start() <= pos <= product.end()
                           for pos, slot in asked):
        asked.append((product.start(), "product_advised"))
    asked.sort()
    # An attribute right before the interrogative ("…đi size nào") is what is asked; one
    # further back ("bé nhà mình …") is the subject of the sentence, not a second question.
    if distance and min(distance.values()) <= 12:
        asked = [(pos, slot) for pos, slot in asked if distance.get(slot, 0) <= 25]
    seen, ordered = set(), []
    for _, slot in asked:
        if slot not in seen:
            seen.add(slot)
            ordered.append(slot)
    if "order_id" in ordered and re.search(r"\b(?:doi|cap nhat|sua|thay doi|chuyen) dia chi\b", s):
        # "cập nhật địa chỉ cho đơn nào?", "cho em mã đơn cần đổi địa chỉ": the order is
        # asked; the address change is the topic of the request.
        ordered.remove("delivery_area") if "delivery_area" in ordered else None
    return ordered


def extract_questions(text: str) -> list[dict]:
    out = []
    for sentence, clause in _clauses(text):
        if not _is_question(clause):
            continue
        # Position-aligned folding, so a folded match can be checked against its accents.
        s = _fold_aligned(clause)
        sentence_folded = normalize(sentence)
        asks_value = _asks_value(clause, s)
        confirms = bool(_CONFIRM.search(s) or re.search(r"\bvẫn\b", clause, re.I)) and not asks_value
        # A yes/no proposal by the agent ("anh có muốn cân nhắc X, phù hợp phòng 30m² không")
        # asks for a decision, not for the attribute it happens to mention; so does a
        # confirmation of an action ("em chốt một máy giao về … phải không ạ?").
        proposal = (not asks_value and not _REQUEST.search(s)
                    and bool(_OFFER.search(s) or _OFFER.search(sentence_folded)
                             or (confirms and _ACTION_VERB.search(s))))
        slots = [] if proposal else _asked_attributes(clause, s)
        if confirms and not slots and not proposal:
            # "…Xiaomi 4 Pro đúng không ạ?" confirms the product under discussion.
            if product_mentions(clause) or re.search(r"\b(?:san pham|mau|loai)\b", s) \
                    or re.search(r"\bmáy (?:này|đó|kia)\b", clause.lower()):
                slots = ["product_advised"]
            else:
                slots = [slot for slot, pattern in _ATTRIBUTES if re.search(pattern, s)][:1]
        if not slots and _COURTESY.search(s):
            slots = ["courtesy"]
        if not slots and asks_value:
            # A value question whose attribute was just named ("COD, chuyển khoản, MoMo…
            # anh muốn chọn cách nào?") asks for that attribute; it is never an offer,
            # whatever verb it uses.
            before = normalize(text[max(0, text.find(clause) - 160):max(0, text.find(clause))])
            named = [(m.end(), slot) for slot, pattern in _ATTRIBUTES
                     if slot not in {"product_advised", "blocker", "in_stock"}
                     for m in re.finditer(pattern, before)]
            slots = [max(named)[1]] if named else ["unknown"]
        if not slots:
            offer = proposal or _OFFER.search(s) or (_OFFER.search(sentence_folded) and not asks_value)
            if _COURTESY.search(s):
                slots = ["courtesy"]
            elif offer:
                slots = ["action_offer"]
            else:
                slots = ["unknown"]
        kind = "confirm" if confirms else "open"
        for slot in slots:
            item = {"slot": slot, "type": kind, "text": clause}
            if item not in out:
                out.append(item)
    return out


# -- legacy numeric helper (used by facts_used matching) -------------------------------

_NUMBER = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)"
_MONEY_RE = re.compile(
    rf"(?<![\w]){_NUMBER}\s*(?:triệu|trieu|tr)(?:\s+{_NUMBER}\s*(?:nghìn|nghin|ngàn|ngan|k))?\s*(?:đồng|dong|đ|vnd)?(?!\w)|"
    rf"(?<![\w]){_NUMBER}\s*(?:nghìn|nghin|ngàn|ngan|k)\s*(?:đồng|dong|đ|vnd)?(?!\w)|"
    rf"(?<![\w]){_NUMBER}\s*(?:đồng|dong|đ|vnd)(?!\w)|"
    r"(?<![\w])\d{1,3}(?:[.,]\d{3})+(?!\w)", re.I)


def _amount(token: str) -> int:
    s = normalize(token)
    total = Decimal(0)
    for match in re.finditer(rf"({_NUMBER})\s*(trieu|tr|nghin|ngan|k)?", s):
        raw, unit = match.groups()
        if unit:
            number = Decimal(raw.replace(",", "."))
        elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
            number = Decimal(raw.replace(".", "").replace(",", ""))
        else:
            number = Decimal(raw.replace(",", "."))
        total += number * {"trieu": 1000000, "tr": 1000000, "nghin": 1000,
                           "ngan": 1000, "k": 1000}.get(unit, 1)
    return int(total)


def numeric_values(text: str) -> set[int]:
    """Money amounts in text, written in digits or (accented) words."""
    return {_amount(match.group()) for match in _MONEY_RE.finditer(text)} | money_values(text)
