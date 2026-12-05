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

from ecommerce_callcenter_agent.catalog.provider import Catalog, active_catalog
from ecommerce_callcenter_agent.perception.numbers import money_values, normalize_money, parse_spoken_number

EXTRACTOR_VERSION = "2.4.3"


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


@lru_cache(maxsize=4)
def _catalog(catalog: Catalog) -> tuple[tuple[str, frozenset[str], frozenset[str], frozenset[str]], ...]:
    """(sku, brand tokens, distinctive name tokens, category words) per catalog product."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import resolver_for

    rows = []
    for sku, product in resolver_for(catalog).products.items():
        name = re.split(r"\s+[—-]\s+", product["name"])[0]
        tokens = set(re.findall(r"[a-z0-9]+", normalize(name)))
        brand = set(re.findall(r"[a-z0-9]+", normalize(product.get("brand") or "")))
        # Edition labels are not category clues. In particular, “bán” in “shop bán ...”
        # folds to “bản” and used to rank a discontinued edition above the current model.
        category = (tokens & _GENERIC_NAME) - brand - {"ban", "ngung"}
        rows.append((sku, frozenset(brand), frozenset(tokens - _GENERIC_NAME), frozenset(category)))
    return tuple(rows)


_NAME_NUMBER = re.compile(rf"(?<!\w)({_SPAN})(?!\w)", re.I)


def name_digits(text: str) -> str:
    """Spoken numbers as digits, for matching model names: "Xiaomi Smart bốn Lite" is
    the "4 Lite", "RunLite Hai Pro" the "2 Pro", "Kangaroo mười lõi" the "10 lõi"."""
    def digit(match: re.Match) -> str:
        value = _number(match[1])
        return str(value) if value is not None else match[0]
    return _NAME_NUMBER.sub(digit, unicodedata.normalize("NFC", text or ""))


@lru_cache(maxsize=4)
def _numbered_accessories(catalog: Catalog) -> tuple[tuple[tuple[str, ...], str], ...]:
    """Model identifiers of catalog accessories, even when the brand is omitted."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import resolver_for

    names: dict[tuple[str, ...], list[str]] = {}
    for sku, product in resolver_for(catalog).products.items():
        if not str(product.get("category", "")).endswith("/phu-kien"):
            continue
        words = re.findall(r"[a-z0-9]+", normalize(product["name"]))
        signature = tuple(w for w in words if w not in _ACCESSORY_FILLERS)
        if len(signature) >= 3 and signature[0] in _ACCESSORY and any(w.isdigit() for w in signature):
            names.setdefault(signature, []).append(sku)
    return tuple((signature, skus[0]) for signature, skus in names.items() if len(skus) == 1)


_ACCESSORY_FILLERS = frozenset({"bo", "loc", "thay", "the"})


def product_mentions(text: str) -> list[tuple[int, str]]:
    """``(token index, sku)`` for every catalog product the text names unambiguously."""
    normalized = normalize(name_digits(text))
    words = re.findall(r"[a-z0-9]+", normalized)
    found = []
    # Also recognize explicit catalog SKU codes (e.g. "SKU-AB-1") at their token position.
    catalog = active_catalog()
    rows = _catalog(catalog)
    sku_lookup = {row[0].lower(): row[0] for row in rows}
    for m in re.finditer(r"(?<![a-z0-9-])sku-[a-z0-9]+(?:-[a-z0-9]+)*(?![a-z0-9-])", normalized):
        code = m.group()
        matched_sku = sku_lookup.get(code)
        if matched_sku is None:
            # Variant SKU (e.g. sku-sn-run1-43-den) -> longest matching parent catalog SKU.
            parents = [sku for key, sku in sku_lookup.items() if code.startswith(key + "-")]
            if parents:
                matched_sku = max(parents, key=len)
        if matched_sku is not None:
            tok_index = len(re.findall(r"[a-z0-9]+", normalized[:m.start()]))
            found.append((tok_index, matched_sku))
    for index, word in enumerate(words):
        candidates = [row for row in rows if word in row[1]]
        if not candidates:
            continue
        # The model name follows its brand. Words before it only say whether an accessory
        # is meant ("màng lọc AirPure"); they may belong to another, earlier mention.
        # Stop the forward window at bundle/gift/clause boundaries ("AirPure X kèm màng lọc")
        # so an attached gift never turns the main machine into an accessory SKU.
        raw_window = words[index:index + 6]
        for cut in range(1, len(raw_window)):
            if raw_window[cut] in {"kem", "tang", "qua", "gom", "va", "hoac", "hay", "gia", "thi"}:
                raw_window = raw_window[:cut]
                break
        window = set(raw_window)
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
    accessory_words = [(index, word) for index, word in enumerate(words) if word not in _ACCESSORY_FILLERS]
    accessory_tokens = tuple(word for _, word in accessory_words)
    for signature, sku in _numbered_accessories(catalog):
        for offset, (index, head) in enumerate(accessory_words):
            if head == signature[0] and accessory_tokens[offset:offset + len(signature)] == signature:
                if not any(found_sku == sku and abs(position - index) <= len(signature)
                           for position, found_sku in found):
                    found.append((index, sku))
    return sorted(found)


_BUNDLE_GIFT_BEFORE = re.compile(
    r"(?:^|[\s,(])(?:tang kem|kem theo|di kem|kem qua|gom qua|kem)\b[^,.;:!?\n]{0,35}$"
)
_COMPARATIVE_MOD_BEFORE = re.compile(
    r"\b(?:so voi|hon|khac voi|(?:phu )?hop voi|tuong thich(?: voi)?|"
    r"dung chung(?: voi| cho)?|dung cho|danh cho)"
    r"(?:\s+(?:may|mau|doi|dong|ban|chiec|loai|ca))?$"
)


def _filter_modifier_mentions(text: str, mentions: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Drop product mentions that appear strictly as comparative/compatibility objects
    ("Urban Classic rẻ hơn RunLite 1") when an earlier subject product exists."""
    if len(mentions) < 2:
        return mentions
    words = re.findall(r"[a-z0-9]+", normalize(name_digits(text)))
    kept = []
    for pos, sku in mentions:
        prev = " ".join(words[max(0, pos - 6):pos])
        if kept and _COMPARATIVE_MOD_BEFORE.search(prev):
            continue
        kept.append((pos, sku))
    return kept or mentions


def _subject(head: str, clause: str, before: str) -> str | None:
    """The product a figure is about: named before it in the clause, else earlier in reply.

    ``head`` is the verbatim reply text before this clause; ``before`` is the canonical
    clause text up to the figure. The nearest earlier non-gift, non-modifier mention wins.
    """
    in_clause = _filter_modifier_mentions(before, product_mentions(before))
    if in_clause:
        # "AirPure X kèm màng lọc thay thế, giá 4.890.000đ": the bundled accessory after
        # "kèm" / "tặng kèm" is a gift modifier, not the product being priced.
        if len(in_clause) >= 2 and _is_accessory(in_clause[-1][1]):
            non_acc = [(pos, sku) for pos, sku in in_clause if not _is_accessory(sku)]
            if non_acc and _BUNDLE_GIFT_BEFORE.search(normalize(before)):
                return non_acc[-1][1]
        return in_clause[-1][1]
    earlier = _filter_modifier_mentions(head, product_mentions(head))
    if earlier:
        # "Xiaomi 4 Lite ... Màng lọc thay thế shop có bán, giá 590.000": an accessory named
        # after the last product is what the figure is about, and it has no brand here.
        tail = " ".join(re.findall(r"[a-z0-9]+", normalize(name_digits(head)))[earlier[-1][0] + 1:])
        if re.search(r"\b(?:mang loc|loi loc|combo|tui tru|phu kien)\b", tail + " " + normalize(before)):
            return None
        return earlier[-1][1]
    whole = _filter_modifier_mentions(clause, product_mentions(clause))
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
_CONDITIONAL = re.compile(r"\b(?:neu|(?<!khong )khi|mien la|voi dieu kien|dieu kien (?:la|de)|truong hop|tuy|khi nao|"
                          r"luc nao|sau khi)\b|\bmoi (?:doi|duoc|giao|ap dung)\b")
_HISTORICAL = re.compile(r"\b(?:da het hieu luc|het hieu luc|chinh sach cu|ban cu|truoc day|"
                         # "cũ" (old), never the "cụ" of "cụ thể": both fold to "cu". Not
                         # "giá cũ": an old price has its own field, previous_price_vnd.
                         r"(?:muc (?:phi )?|phi )cu(?! the))\b")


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
    ("price_difference_vnd", r"(?:cao|thap|dat|re|nhieu|it|nhich|vuot|lo) hon(?: [^,;]{0,25})?|chenh(?: lech)?|"
                             r"bu (?:them|chenh)|tra them|hon kem"),
    ("budget_vnd", r"ngan sach|tam tien|muc (?:anh|chi|minh|co|chu) (?:tinh|du tinh|dua|muon|chi)|"
                   r"trong (?:tam|muc)|du tinh chi|giu (?:dung|trong|o)(?: muc)?|duoi|khoang|tam"),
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
#: A quote dated in the past and attributed to the agent: "hôm 12/03 em báo", "lần trước
#: em tư vấn". Not "bảo hành" (warranty), which folds to the same "bao".
_PAST_MARK = r"(?:(?:hom|ngay|lan|tuan|thang)\s+(?:\d{1,2}/\d{1,2}|truoc)|hom qua)"
_QUOTE_VERB = r"(?:bao(?! hanh)|tu van|chot|gui)"
_QUOTED_BEFORE = re.compile(
    # "hôm 25/09 em báo …" and "em báo anh hôm 15/10 là …": the date before or after.
    rf"\b{_PAST_MARK}\b[^,;]{{0,70}}\b{_QUOTE_VERB}\b|"
    rf"\b{_QUOTE_VERB}\b[^,;]{{0,30}}\b{_PAST_MARK}\b")
#: "tư vấn" folds to "tu van", so the plain "vẫn" of ``_CURRENT`` cannot be used here.
_NOW = re.compile(r"\b(?:hom nay|hien tai|hien nay|bay gio|van (?:la|giu|con))\b")
_MONEY_TOKEN = re.compile(r"(?<![\d.,])(\d+) đồng\b")


def _money_field(left: str, clause_folded: str, raw_left: str = "") -> str | None:
    """The field of an amount, from the nearest cue before it in the clause.

    ``left`` is folded; ``raw_left`` is the same span with accents, consulted where folding
    merges two words: "giá" (price) and "gia" (as in "gia dụng", household goods).
    """
    if re.search(r"\b(?:tren|duoi|toi thieu|tu)\s*$", left) and not re.search(
            r"\b(?:giam|bot|tru)\b[^,;]{0,25}\btu\s*$", left):
        return "threshold_vnd"
    if re.search(r"\b(?:ngan sach|tam tien)(?: (?:cua )?(?:anh|chi|minh|co|chu|ban|em))?\s*$", left):
        # "nhích hơn ngân sách 5 triệu": the figure right after "ngân sách" is the budget,
        # whatever comparison word comes earlier.
        return "budget_vnd"
    budget_context = bool(re.search(r"ngan sach|tam tien|du tinh|muon chi|muc (?:anh|chi|minh|co|chu)|"
                                    r"giu (?:dung|trong|o)", clause_folded))
    best, best_end = None, -1
    for field, pattern in _MONEY_CUE_ANYWHERE:
        for match in pattern.finditer(left):
            word = match.group()
            if raw_left and re.match(r"gia(?:\s|$)", word) and \
                    raw_left[match.start():match.start() + 3] != "giá":
                continue
            if raw_left and field == "price_vnd" and re.fullmatch(r"chi(?: con)?|con(?: lai)?", word) \
                    and (not re.match(r"chỉ|còn", raw_left[match.start():match.end()])
                         # "địa chỉ" (address) is not "chỉ (còn)".
                         or re.search(r"địa\s*$", raw_left[:match.start()])):
                # Folding merges "chỉ"/"còn" (only/remaining: a price follows) with "chị"
                # (the customer) and "con" (child): "ngân sách của chị 200.000đ" is no price.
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
    if best in {"delivery_fee_vnd", "surcharge_vnd", "fee_vnd", "bulky_fee_vnd", "cod_fee_vnd"} \
            and raw_left and re.search(r"\b(?:cộng|tổng)\b", raw_left) \
            and re.search(r"\b(?:thành|là|bằng)\s*$", raw_left):
        # "cộng phí giao 25.000đ thành 1.546.000đ": adding a fee yields the order total.
        # Uses accented "thành" so place names ("nội thành", "Bình Thạnh") never match.
        return "total_vnd"
    if best not in {"price_vnd", "total_vnd", "list_price_vnd"} and re.search(
            r"\b(?:nen (?:la|con)|chi con|con lai|thanh|xuong con|con)\s*$", left):
        # "...không áp dụng giảm giá nên là X", "giảm 300.000 còn X": X is the price.
        return "price_vnd"
    if best in {"promo_discount_vnd"} and re.search(r"\btu\b", gap) and not re.search(r"\b(?:xuong|con)\b", gap):
        return "list_price_vnd"
    if best == "price_vnd" and re.search(r"\btu gia(?: goc| niem yet| ban dau| chua giam)?\s*$", left):
        # "giảm 10% từ giá 1.000.000đ": the figure a discount starts from is the list price.
        return "list_price_vnd"
    if best in {"price_vnd", "previous_price_vnd"} and _QUOTED_BEFORE.search(left) \
            and not _NOW.search(left):
        # "Hôm 12/03 em tư vấn … với giá X", "hôm 12/03 em báo chị giá X": a dated quote.
        return "previous_price_vnd"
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
#: "kết thúc ngày 22/10" dates a running promotion; only "đã kết thúc" or an explicit
#: refusal to extend/grant an expired promo says it has ended.
_PROMO_OFF = re.compile(r"\b(?:khong|chua) (?:co|con|ap dung|duoc)\b|het han|da het|da ket thuc|"
                        r"ket thuc roi|het hieu luc|khong ap dung chung|het qua|"
                        r"khong(?: the)? (?:gia han|tang bu|giu (?:uu dai|khuyen mai|qua|ma)|"
                        r"ap dung (?:ngoai le|lai|them))|"
                        r"chua (?:bat dau|cong bo|dien ra|co hieu luc)")
#: An end still to come, so the promotion runs today: "sẽ không còn", "qua ngày mai là
#: không còn", "hết hạn hôm nay" (it lasts until the end of today).
_ENDS_LATER = re.compile(
    r"\b(?:se|sau (?:ngay|hom|thoi diem|han)[^,;]{0,25}|qua (?:ngay )?mai(?: la)?|"
    r"tu (?:ngay )?mai(?: la)?|"
    # "đơn tạo từ ngày 14/10 trở đi là không còn quà": a rule for later orders. Not "đã
    # hết hạn từ 13/10", which dates an end already past (see _ENDED_ALREADY).
    r"(?:tao|dat|chot|mua)\b[^,;]{0,15}\btu (?:ngay )?\d{1,2}/\d{1,2}(?: tro di)?)\b[^,;]{0,30}"
    r"\b(?:khong con|het|ket thuc)\b|"
    r"\bhet han (?:vao |dung |ngay )?(?:hom nay|cuoi ngay|ngay mai)\b")
#: An end already past ("đã hết hạn", "đã kết thúc"): whatever date follows, it is off now.
_ENDED_ALREADY = re.compile(r"\bda (?:het|ket thuc)\b|\bket thuc roi\b")
_PROMO_ON = re.compile(r"\b(?:dang (?:co|ap dung|giam|tang)|hien (?:co|dang)|duoc (?:tang|giam|tru|ap dung)|"
                       r"tang kem|ap dung (?:den|toi|cho|tu)|con (?:hieu luc|ap dung)|co (?:chuong trinh|uu dai|khuyen mai))\b")
_FREESHIP = re.compile(r"freeship|free ship|mien phi (?:giao|van chuyen|ship|phi giao)|"
                       r"giao(?: hang)?[^,;]{0,30} mien phi|"
                       r"khong (?:mat|tinh) phi (?:giao|ship|van chuyen)|duoc mien phi(?: ship| giao)?")
_NO_FREESHIP = re.compile(r"khong (?:duoc )?(?:freeship|free ship|mien phi (?:giao|van chuyen|ship))|"
                          # "không mất phí giao" is free delivery, not a fee.
                          r"(?<!khong )(?:tinh|mat|thu) phi (?:giao|ship|van chuyen)|"
                          # "chưa đạt mức 2 triệu để được miễn phí vận chuyển": below the threshold.
                          r"(?:chua|khong) (?:dat|du|toi|den)\b[^,;]{0,40}\b(?:mien phi|freeship|free ship)")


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
            prev_item = list(re.finditer(r"\d+\s+dong\b[^,;]{0,25}?\s+(?:va|voi|cung)\s+", left))
            if prev_item:
                # "AirPure Pro còn 7.690.000đ sau khuyến mãi và Karofi 9 lõi 5.990.000đ":
                # stop cues from the earlier item ("sau khuyến mãi") from bleeding into the next item.
                cut = prev_item[-1].end()
                if product_mentions(raw_left[cut:]):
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
            if field is None and _QUOTED_BEFORE.search(left) and not _NOW.search(left):
                # "Xiaomi 4 Pro em báo anh hôm 15/10 là X": a dated quote, no "giá" needed.
                field = "previous_price_vnd"
            elif field is None and re.search(
                    r"\b(?:hom nay|hien tai|bay gio)(?: (?:van|con|chi con|la|cung))*\s*$", left):
                # "hôm nay vẫn 5.490.000đ": today's figure for the product just named.
                field = "price_vnd"
            elif field is None and re.search(
                    r"\b(?:moi|mot|1)\s+(?:cai|chiec|doi|bo|may|mon|hop|tui|goi)(?: (?:la|gia))?\s*$", left):
                # "mỗi cái 590.000đ": explicit per-unit price following a multi-unit total.
                field = "price_vnd"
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
            if field in {"price_vnd", None, "unbound_amount_vnd"} and re.search(
                    r"\b(?:noi thanh|ngoai thanh|lien tinh|noi tinh|tinh khac)(?:\s+[^\s,;]{1,20}){0,3}\s*(?:la\s*)?$", left):
                # "phí ship nội thành 25.000đ", "phí giao nội thành Bình Thạnh 25.000đ": a delivery fee by zone.
                field = "delivery_fee_vnd"
            elif field == "price_vnd" and re.search(
                    r"\bbo\b[^,;]{0,65}\b(?:thi )?con\s*$", left):
                # "bỏ xe đẩy 6.790.000đ thì còn 8.370.000đ": remaining basket subtotal, not unit price.
                field = "total_vnd"
            elif field == "price_vnd" and re.search(
                    r"\b(?:may|san pham|chiec|cai|doi|bo) thu (?:hai|ba|tu|nam|\d)\b[^,;]{0,40}$", left):
                # "máy thứ ba được giảm 50% còn 1.000.000đ": one unit's price in a multi-buy.
                field = "nth_item_price_vnd"
            elif field == "price_vnd" and (
                    (re.search(
                        r"(?<!\()\b(?:[2-9]|[1-9]\d|hai|ba|bon|nam|sau|bay|tam|chin|muoi)\s+"
                        r"(?:cai|chiec|doi|bo|may|quat|noi|ao|quan|mon|san pham|hop|tui|goi)\b"
                        r"(?!\s*(?:gom|bao gom|gom co|nhu|:))",
                        left) and not re.search(r"\b(?:gom|bao gom|gom co)\b", left))
                    or re.match(
                        r"^\s*cho\s+(?:ca\s+)?(?:[2-9]|[1-9]\d)\s+"
                        r"(?:cai|chiec|doi|bo|may|quat|noi|ao|quan|mon|san pham|hop|tui|goi)\b",
                        right)
            ) and not re.search(
                    r"\b(?:moi|mot|1)\s*(?:cai|chiec|doi|bo|may|mon|hop|tui|goi)\b|/\s*(?:cai|chiec|doi|bo|may)|don gia",
                    left + " " + right[:24]):
                # "3 quạt đứng Senko TS16, giá 1.770.000đ" or "giá 12.225.000đ cho cả ba máy":
                # multi-unit subtotal unless marked per-unit or enumerating individual items.
                field = "total_vnd"
            elif field == "price_vnd" and re.search(
                    r"\b(?:mang loc|loi loc|tui tru|phu kien|bo loc|moi lan thay)\b[^,;]{0,45}$", left) \
                    and not _BUNDLE_GIFT_BEFORE.search(left) \
                    and not any(not _is_accessory(sku) for _, sku in product_mentions(" ".join(c[:match.start()].split()[-8:]))):
                # "Màng lọc thay thế giá 690.000đ" (including literal accessory SKUs) names an accessory.
                # "AirPure X kèm màng lọc thay thế hôm nay giá 4.890.000đ" prices AirPure X.
                field = "accessory_price_vnd"
            elif field == "price_vnd" and re.match(
                    r"\W*(?:da |vang |da vang )?(?:mang loc|loi loc|bo loc|phu kien|tui tru)\b",
                    normalize(sentence)) and not re.search(r"\bSKU-[A-Z0-9]", sentence):
                # "Màng lọc HEPA … thay mỗi năm, giá 690.000đ" or
                # "Màng lọc thay thế của AirPure Y dùng chung với AirPure X, hôm nay giá 690.000đ":
                # sentence opens with an accessory subject; any host machine mentioned only as a
                # compatibility modifier ("của/với/cho <machine>") does not turn it into the machine's price.
                mentions_in_s = product_mentions(sentence)
                if not mentions_in_s or all(_is_accessory(sku) for _, sku in mentions_in_s) or re.search(
                        r"\b(?:cua|dung cho|danh cho|thay cho|hop voi|dung chung[^,;]{0,20}voi|tuong thich)\b",
                        normalize(sentence)):
                    field = "accessory_price_vnd"
            if field in {"price_vnd", None, "unbound_amount_vnd"} and (
                    re.match(r"[^.;]{0,50}\b(?:la|chi la|do la) ngan sach\b",
                             f[match.end():match.end() + 80])
                    or (re.search(r"\b(?:do|day) la ngan sach\b", normalize(sentence))
                        and len(re.findall(r"\d[\d.,]*\s*(?:đ|đồng|k|nghìn|triệu)\b", sentence)) == 1)):
                # "Mức 4.500.000đ … đó là ngân sách chị đặt": the figure is the budget, also
                # across a comma when it is the sentence's only amount.
                field = "budget_vnd"
            field = field or "unbound_amount_vnd"
            status = _status(f, match.start(), match.end(), f, unverified)
            if status == "asserted" and field == "price_vnd" and re.search(
                    r"\b(?:chi )?(?:dung|ap dung) duoc (?:cho|voi) (?:size|co|mau|don)\b", left):
                # "Mã ABC-10 chỉ dùng được cho size 40 với giá X": the price under a condition.
                status = "conditional"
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
        # "dự kiến có hàng về ngày 12/03" dates a restock (recorded below): nothing is in
        # stock today. "Hàng về rồi", "đã có hàng lại" says it is. Only a restock said as
        # still to come (a future word, or the date it will arrive) is not stock.
        # "còn hàng thì hôm nay vẫn chưa có" names stock as the topic and denies it.
        restock_said = bool(re.search(r"\b(?:co hang|hang|ve hang) (?:ve|lai|tro lai)\b|"
                                      r"\b(?:ve hang|hang ve)\b", f))
        restock_future = bool(
            # "mới có hàng về", "khoảng 19/10 có hàng về": the arrival is still to come.
            re.search(r"\b(?:du kien|se|sap|cho|doi|khi nao|bao gio|moi)\b", f)
            or re.search(r"\d{1,2}/\d{1,2}[^,;]{0,12}\b(?:co hang|hang ve|ve hang)\b", f)
            or re.search(r"\b(?:ve|lai)\b[^,;]{0,15}\b(?:ngay|vao|tuan|thang|khoang)\s*(?:\d|sau|toi)", f))
        restock_done = bool(re.search(r"\b(?:da|roi)\b", f))
        restock_only = restock_said and restock_future and not restock_done
        # "lên đơn để mai có hàng là gửi": stock that will arrive, not stock today.
        if re.search(r"\b(?:ngay mai|mai|tuan sau|sap) (?:la )?co hang\b", f):
            restock_only = True
        topic_denied = bool(re.search(r"\bcon hang thi\b[^,;]{0,30}\b(?:chua|khong|het)\b", f))
        if _STOCK_FALSE.search(f) or topic_denied:
            add(_named(stock_field, stock_status), False, clause,
                sku=_subject(head, clause, c))
        elif restock_said and restock_done and not restock_future and not _STOCK_TRUE.search(f):
            # "Hàng về rồi chị": the stock has arrived.
            add(_named(stock_field, stock_status), True, clause, sku=_subject(head, clause, c))
        elif _STOCK_TRUE.search(f) and not restock_only:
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
            off = bool(_PROMO_OFF.search(f)) and not (
                _ENDS_LATER.search(f) and not _ENDED_ALREADY.search(f))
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
            # "không có thêm / ưu đãi nào khác / ưu đãi thay thế / ... nữa" denies an
            # *additional* or *replacement* promotion; an already-running promo is not off.
            additional = off and bool(re.search(r"\b(?:khac|them|nua|thay the)\b", f))
            # ``promo_active`` is a price promotion: BTC keys a gift by its code
            # (``promo_<CODE>_active``) and free delivery as ``freeship``. A clause
            # that names only a gift and/or free delivery/COD is recorded under those.
            discount_kind = bool(re.search(
                r"\b(?:giam|ma giam|voucher|chiet khau|thu cu doi moi|dong gia|sale|off)\b|"
                r"\btru \d|\bbot \d|\d+ ?%", f))
            gift_kind = bool(re.search(r"tặng|\bquà\b", c.lower()))
            perk_kind = bool(_FREESHIP.search(f) or re.search(r"mien phi (?:phi )?(?:thu ho|cod)", f))
            perk_only = (gift_kind or perk_kind) and not discount_kind
            # "mã ABC-01 đó đã hết hạn" is about that code, recorded under its own field;
            # it says nothing about whether another promotion runs today.
            named_code_off = off and any(
                o["field"].endswith("_active") and o["field"].startswith(("promo_", "unverified:promo_"))
                and o["field"] not in {"promo_active", "unverified:promo_active"} and o["text"] == clause
                for o in out)
            # "ưu đãi cũ không còn", "không còn giảm như lần trước": the earlier offer ended.
            # It must be said to have *ended* ("không còn", "đã hết"): "mẫu chị hỏi không có
            # khuyến mãi" is today's state of the product asked about, not an old offer.
            ended = bool(re.search(r"\b(?:khong con|da het|het han|da ket thuc|ket thuc roi|"
                                   r"het hieu luc)\b", f))
            previous_off = ended and bool(re.search(
                r"\b(?:cu|nhu lan truoc|lan truoc|hom truoc|truoc day|truoc do)\b|"
                r"\b(?:uu dai|chuong trinh|ma|khuyen mai|muc giam)(?: ma)? (?:anh|chi|co|chu|minh) "
                r"(?:nhac|noi|doc|thay|nghe)\b", f))
            if not conditional and not eligibility and not exception and not gift \
                    and not additional and not named_code_off \
                    and not re.search(r"tu y giam|khong duoc (?:tu y )?giam", f):
                field = ("previous_promo_active" if previous_off
                         else "promo_gift_active" if perk_only and gift_kind
                         else None if perk_only else "promo_active")
                if field is None:
                    pass
                elif off and promo_named:
                    add(_named(field, promo_status), False, clause)
                elif (_PROMO_ON.search(f) or re.search(r"\b(?:dang|hien|con|tang|ap dung|giam)\b", promo_rest)
                      or (field == "promo_gift_active" and re.search(r"\b(?:tang|kem)\b", f))) \
                        and promo_named and not off:
                    add(_named(field, promo_status), True, clause)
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
                     r"phi doi[^,;]{0,10}(?:la )?(?<![\d.])0\b", f):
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


# -- call-level binding ---------------------------------------------------------------

def _same_product(a: str, b: str) -> bool:
    """A product named in speech (``SKU-A``) and a variant of it (``SKU-A-40-DEN``) are
    one; two catalog products (``SKU-A``, ``SKU-A-2024``) are two."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return long.startswith(short + "-") and long not in {row[0] for row in _catalog(active_catalog())}


def _is_accessory(sku: str) -> bool:
    """A replacement filter, cartridge or bag (catalog category ``*/phu-kien``): bought for a
    product, never the call's subject unless ordered."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    product = resolver.product(resolver.parent_of(sku) or sku) or {}
    return str(product.get("category") or "").endswith("phu-kien")


#: Fields that state something about one product, compared with that product's ground truth.
PRODUCT_FIELDS = frozenset({"price_vnd", "list_price_vnd", "in_stock", "stock_qty",
                            "promo_discount_vnd", "promo_discount_pct"})


def main_product(rows: list[dict]) -> str | None:
    """The product one call is about, from that call's rows in turn order.

    BTC's ``ground_truth_facts`` hold one ``price_vnd`` / ``in_stock`` per call: those of
    the product the call settles on. That is the product ordered in the call, else the last
    non-accessory product whose price the agent stated (in that turn: the most stated, then
    the first named). Customers move between products during a call; the last quoted one
    is where the conversation ended up.
    """
    ordered = None
    stated: list[tuple[int, int, int, int, str]] = []   # (quoted_priority, turn, count, -position, sku)
    quoted_ever: set[str] = set()
    quoted_last: str | None = None
    for turn, row in enumerate(rows):
        for call in row.get("tool_calls") or []:
            args, result = call.get("args") or {}, call.get("result")
            if call.get("name") == "order.create" and isinstance(result, dict) \
                    and result.get("order_id") and not result.get("error"):
                lines = [args] + [item for item in args.get("items") or [] if isinstance(item, dict)]
                skus = [line["sku"] for line in lines if line.get("sku")]
                if skus:
                    ordered = next((s for s in skus if not _is_accessory(s)), skus[0])
            if call.get("name") in {"pricing.get_quote", "pricing.quote_order"} \
                    and isinstance(result, dict) and not result.get("error"):
                if result.get("sku"):
                    quoted_ever.add(result["sku"])
                    if not _is_accessory(result["sku"]):
                        quoted_last = result["sku"]
                for unit in result.get("units") or []:
                    if isinstance(unit, dict) and unit.get("sku"):
                        quoted_ever.add(unit["sku"])
                        if not _is_accessory(unit["sku"]):
                            quoted_last = unit["sku"]
        counts: dict[str, list[int]] = {}
        quoted_in_turn = {
            (call.get("result") or {}).get("sku") or (call.get("args") or {}).get("sku")
            for call in row.get("tool_calls") or []
            if call.get("name") in {"pricing.get_quote", "catalog.search"}
            and isinstance(call.get("result"), dict) and not call["result"].get("error")
        }
        customer_named = {sku for _, sku in product_mentions(row.get("customer_text") or "")}
        for position, claim in enumerate(row.get("claims") or []):
            sku = claim.get("sku")
            if not sku or _is_accessory(sku):
                continue
            is_quoted = any(_same_product(sku, q) for q in quoted_ever)
            # Count direct unit prices, plus multi-unit totals for SKUs actually priced by
            # a pricing tool (e.g. "4 cái quạt Senko TS16 là 2.360.000đ" alongside a catalog list).
            if claim["field"] == "price_vnd" or (claim["field"] == "total_vnd" and is_quoted):
                clause_f = normalize(claim.get("text") or "")
                unsolicited_alt = bool(stated) and (
                    (re.match(r"^\s*neu\b", clause_f)
                     and not any(_same_product(sku, s) for s in (customer_named | {s for s in quoted_in_turn if s})))
                    or (bool(re.search(r"\b(?:em |ben em |shop )?goi y\b", clause_f))
                        and not any(_same_product(sku, s) for s in customer_named))
                )
                if unsolicited_alt:
                    continue
                counts.setdefault(sku, [0, position])[0] += 1
        for sku, (count, first) in counts.items():
            # Prefer products actually priced via pricing tools over catalog-search listings.
            prio = 1 if any(_same_product(sku, q) for q in quoted_ever) else 0
            stated.append((prio, turn, count, -first, sku))
    if ordered:
        return ordered
    return max(stated)[4] if stated else quoted_last


def bind_call_claims(rows: list[dict]) -> list[dict]:
    """Rename the product claims of one call (rows in turn order) by their product.

    A price the agent states for a product other than the call's main one (an
    alternative, a compared model, an accessory) is still recorded, as ``alt_price_vnd``
    with its ``sku`` and the ``main_sku`` it was told apart from: auditable, checkable
    against the catalog, but not read as the main product's price. A gift claim
    (``promo_gift_active``) takes its code when the call's tools applied exactly one gift
    promotion, as BTC names it (``promo_<CODE>_active``); a gift no tool applied is a plain
    ``promo_active`` claim, so an invented one is still scored. Values never change.

    Which product is "main" is a mapping onto BTC's one-price-per-call ground truth, not a
    fact about the turn. The prices it sets apart are checked against the call's own quotes
    by ``scripts/eval/price_consistency.py``, so none goes unchecked.
    """
    main = main_product(rows)
    gifts = {promo["promo_code"]
             for row in rows for call in row.get("tool_calls") or []
             if isinstance(call.get("result"), dict)
             for promo in call["result"].get("applied_promos") or []
             if isinstance(promo, dict) and promo.get("type") == "gift" and promo.get("promo_code")}
    for row in rows:
        bound = []
        for claim in row.get("claims") or []:
            claim = dict(claim)
            field, sku = claim["field"], claim.get("sku")
            if field in PRODUCT_FIELDS and sku and _is_accessory(sku) \
                    and not (main and _same_product(sku, main)):
                # An accessory (category */phu-kien) is never the host machine's price_vnd
                # unless the customer actually ordered that accessory.
                claim["field"] = "accessory_price_vnd" if field == "price_vnd" else f"alt_{field}"
                if main:
                    claim["main_sku"] = main
            elif field in PRODUCT_FIELDS and main and sku and not _same_product(sku, main):
                claim["field"], claim["main_sku"] = f"alt_{field}", main
            elif field.rsplit(":", 1)[-1] == "promo_gift_active" and len(gifts) == 1:
                claim["field"] = f"{field[:-len('promo_gift_active')]}promo_{next(iter(gifts))}_active"
            elif field == "promo_gift_active" and not gifts and claim.get("value") is True:
                # A gift no tool of this call applied is a promotion the agent asserts on its
                # own: it stays a promotion claim, so a made-up gift is scored as one.
                claim["field"] = "promo_active"
            bound.append(claim)
        row["claims"] = bound
    return rows


def bind_trace_claims(rows: list[dict]) -> list[dict]:
    """:func:`bind_call_claims` over trace rows (any order), call by call; returns ``rows``."""
    calls: dict[tuple, list[dict]] = {}
    for row in rows:
        calls.setdefault((row["scenario_id"], row["call"]), []).append(row)
    for call_rows in calls.values():
        bind_call_claims(sorted(call_rows, key=lambda r: r["turn"]))
    return rows


def bind_trace_file(path) -> None:
    """Rewrite a finished trace with call-bound claims (rows and their order unchanged)."""
    import json
    path = Path(path)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    bind_trace_claims(rows)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                    encoding="utf-8")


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
