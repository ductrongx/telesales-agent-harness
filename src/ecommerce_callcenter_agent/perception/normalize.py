"""Conservative messaging normalization; source evidence is never overwritten."""
import re
import unicodedata

from ecommerce_callcenter_agent.guardrails.pii import TOKEN, safe_text
from ecommerce_callcenter_agent.perception.accents import restore


CHAT_WORDS = {
    "ko": "không", "k0": "không", "khong": "không", "khoong": "không",
    "khum": "không", "hok": "không", "khg": "không", "hông": "không",
    "sp": "sản phẩm", "spham": "sản phẩm", "dc": "được", "đc": "được", "duoc": "được",
    "ntn": "như thế nào", "bnh": "bao nhiêu", "bnhieu": "bao nhiêu",
    "vs": "với", "mik": "mình", "mún": "muốn", "muon": "muốn",
    "rùi": "rồi", "ròi": "rồi", "trc": "trước", "lun": "luôn",
    "ib": "nhắn tin", "inb": "nhắn tin", "rep": "trả lời",
    "freeship": "miễn phí vận chuyển", "sz": "size", "sl": "số lượng",
    "hnay": "hôm nay", "hqua": "hôm qua", "bth": "bình thường", "tks": "cảm ơn",
    "nv": "nhân viên", "nvien": "nhân viên", "cskh": "chăm sóc khách hàng",
    "tvv": "tư vấn viên", "ktv": "kỹ thuật viên", "ql": "quản lý", "qly": "quản lý",
    "sdt": "số điện thoại", "stt": "số thứ tự", "dchi": "địa chỉ", "đchi": "địa chỉ",
    # Not "k" (kg, nghìn) nor "bn" (bạn): ambiguous alone, so left for the context rules.
    "kh": "không", "hk": "không", "v": "vậy", "j": "gì", "bít": "biết",
}
_WORDS = re.compile(
    r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, CHAT_WORDS), key=len, reverse=True))
    + r")(?![\w-])", re.I,
)
_PHRASES = {
    "ngan sach": "ngân sách", "bao hanh": "bảo hành", "doi tra": "đổi trả",
    "khuyen mai": "khuyến mãi", "giam gia": "giảm giá", "het hang": "hết hàng",
    "con hang": "còn hàng", "phi ship": "phí ship", "free ship": "miễn phí vận chuyển",
    "khong qua": "không quá", "toi da": "tối đa",
    "buu dien": "bưu điện", "chuyen phat nhanh": "chuyển phát nhanh",
    "tien mat": "tiền mặt", "chuyen khoan": "chuyển khoản", "thanh toan": "thanh toán",
    "nhan hang": "nhận hàng",
}
_PHRASE = re.compile(
    r"(?<![\w-])(?:" + "|".join(re.escape(k) for k in _PHRASES) + r")(?![\w-])", re.I,
)
# Leave codes, models, links, social handles and code-formatted text untouched.
# Explicit code labels win before the generic mixed-letter/digit alternative.
_PROTECTED = re.compile(
    TOKEN.pattern + r"|\[\[[^\]\n]*\]\]|`[^`\n]*`|(?i:https?://|www\.)[^\s<>]+"
    r"|(?<!\w)[@#][\w.-]+"
    r"|(?<!\w)(?i:sku|model|order(?:\s+id)?|mã(?:\s+(?:đơn|giảm giá|khuyến mãi))?|ma(?:\s+don)?)"
    r"(?:\s*[:#]\s*|\s+)[\"']?(?=[A-Za-z0-9_.-]*\d|[A-Z][A-Z0-9_.-]+)[A-Za-z0-9][A-Za-z0-9_.-]*[\"']?(?![\w.-])"
    r"|(?<!\w)[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)+(?!\w)"
    r"|(?<!\w)[A-Za-z_]+\d[A-Za-z0-9_]*(?!\w)"
)
_MONEY = re.compile(
    r"(?<![\w.-])(?P<number>\d+(?:[.,]\d+)*)\s*"
    r"(?P<unit>trieu|triệu|tr|nghin|nghìn|ngan|ngàn|k|dong|đồng|vnd|đ)(?![\w-])", re.I,
)
_MONEY_UNITS = {
    "trieu": "triệu", "triệu": "triệu", "tr": "triệu",
    "nghin": "nghìn", "nghìn": "nghìn", "ngan": "ngàn", "ngàn": "ngàn",
    "k": "nghìn", "dong": "đồng", "đồng": "đồng", "vnd": "đồng", "đ": "đồng",
}
_MONEY_CUE = re.compile(
    r"(?:giá|gia|ngân sách|ngan sach|phí|phi|tiền|tien|tổng|tong|dưới|duoi|trên|tren)"
    r"(?:\s+(?:là|la|khoảng|khoang|tầm|tam|dưới|duoi|trên|tren|tối đa|toi da|không quá))*\s*$", re.I,
)
_PREDICATE = r"(?:còn|con|có|co|được|mua|lấy|lay|chốt|chot|đổi|doi|thích|thich|cần|can|muốn|nhận|nhan|phải|phai)"
_COMPACT_PRICE = re.compile(
    r"(?P<millions>\d{1,3})\s*(?:tr|củ|cu)\s*(?P<tail>\d{1,3})(?![\w.,-])", re.I)


def _clean(part: str) -> str:
    typed = part
    part = part.replace("\u200b", "").replace("\ufeff", "")
    part = re.sub(r"\s+", " ", part)
    # Stretched letters ("quááá", "đượccc"): Vietnamese never repeats a letter three times.
    part = re.sub(r"([^\W\d_])\1{2,}", r"\1", part)
    # Address labels with a colon have already been vaulted at runtime admission.
    part = re.sub(r"(?<!\w)(?:đ/?c|dc|dia chi)\s*[:：]", "địa chỉ:", part, flags=re.I)
    part = _PHRASE.sub(lambda m: m.group() if m.group().istitle()
                       else _PHRASES[m.group().casefold()], part)
    part = _WORDS.sub(lambda m: CHAT_WORDS[m.group().casefold()], part)
    part = re.sub(r"(?<![\w-])(?:kh[oô]ng{2,}|ko{2,})(?![\w-])", "không", part, flags=re.I)
    part = re.sub(r"(?<![\w-])đượ[c]{2,}(?![\w-])", "được", part, flags=re.I)
    # Single letters and ck/bh/bn are contextual, not blanket substitutions.
    part = re.sub(r"(?<![\w-])k(?=\s+" + _PREDICATE + r"\b)", "không", part)
    part = re.sub(r"(?P<verb>còn|con|có|co|được)(?P<space>\s+)k(?=\s*[?!.,]*(?:$|\s))",
                  lambda m: m["verb"] + m["space"] + "không", part)
    part = re.sub(r"(?P<label>giá|gia|phí|phi|ship)\s+bn(?![\w-])",
                  lambda m: {"gia": "giá", "phi": "phí"}.get(m["label"].casefold(), m["label"]) + " bao nhiêu",
                  part, flags=re.I)
    part = re.sub(r"(?<![\w-])bh(?=\s+\d+\s*(?:tháng|thang|năm|nam)\b)",
                  "bảo hành", part, flags=re.I)
    part = re.sub(r"\bbh\s+bn(?=\s+(?:tháng|thang|năm|nam)\b)", "bảo hành bao nhiêu", part, flags=re.I)
    part = re.sub(r"\b(?:call|goi)\s+lai\b", "gọi lại", part, flags=re.I)
    if re.search(r"\b(?:gọi lại|hẹn gọi)\b", part, re.I):
        part = re.sub(r"\b(?:luc)\s+(?=\d)", "lúc ", part, flags=re.I)
        part = re.sub(r"\b(2[0-3]|[01]?\d)\s*r\b", r"\g<1>h30", part, flags=re.I)
    part = re.sub(r"\b(?:chot|chốt)\s+(\d+)\s*c\b", r"chốt \1 cái", part, flags=re.I)
    part = re.sub(r"(?<![\w-])tt(?=\s+(?:tiền mặt|tien mat|cod|chuyển khoản|chuyen khoan)\b)",
                  "thanh toán", part, flags=re.I)
    part = re.sub(r"(?P<cue>thanh toán|thanh toan|trả tiền|tra tien|trả|tra|thu|bằng|bang)\s+tm(?![\w-])",
                  lambda m: m["cue"] + " tiền mặt", part, flags=re.I)
    part = re.sub(r"(?P<cue>chuyển|chuyen|gửi|gui|giao|qua)\s+(?:bđ|bd)(?![\w-])",
                  lambda m: m["cue"] + " bưu điện", part, flags=re.I)
    part = re.sub(r"(?P<cue>thanh toán|thanh toan|trả tiền|tra tien|chọn|chon|bằng|bang|qua)\s+ck(?![\w-])",
                  lambda m: m["cue"] + " chuyển khoản", part, flags=re.I)
    part = re.sub(r"(?<![\w-])ck(?=\s+(?:trước|truoc|qua ngân hàng|qua ngan hang)\b)",
                  "chuyển khoản", part)
    part = re.sub(r"(?P<cue>hỏi|hoi|bàn với|ban voi)\s+(?P<person>ck|vk)(?![\w-])",
                  lambda m: m["cue"] + (" chồng" if m["person"].casefold() == "ck" else " vợ"),
                  part, flags=re.I)
    part = re.sub(r"(?<![\w-])(?P<person>e|a|c|mk)(?=\s+(?:ơi|oi|muốn|cần|mua|chốt|lấy|hỏi|nhờ|gửi|đặt)\b)",
                  lambda m: {"e": "em", "a": "anh", "c": "chị", "mk": "mình"}[m["person"]], part)
    part = re.sub(r"(?<![\w-])b\s+(?:ơi|oi)\b", "bạn ơi", part, flags=re.I)
    part = re.sub(r"(?P<cue>nhắn tin|trả lời|cho|giúp|gửi)\s+(?P<person>e|a|c)(?![\w-])",
                  lambda m: m["cue"] + " " + {"e": "em", "a": "anh", "c": "chị"}[m["person"]], part)
    part = re.sub(r"(?<![\w-])(?P<verb>con|co)(?=\s+(?:hàng|sản phẩm|size)\b)",
                  lambda m: {"con": "còn", "co": "có"}[m["verb"]], part)
    part = re.sub(r"(?<![\w-])(?:sz|size)([sSmMlL]|[xX][lL]|[xX][xX][lL])(?![\w-])",
                  lambda m: "size " + m[1].upper(), part)
    def money(match: re.Match) -> str:
        unit = match["unit"].casefold()
        # k/K can also denote a resolution/model; a money cue disambiguates it.
        if unit == "k" and not _MONEY_CUE.search(part[max(0, match.start()-80):match.start()]):
            return match.group()
        return match["number"] + " " + _MONEY_UNITS[unit]
    # Last, so the word rules above still see the text as typed; then whatever they did not know
    # (most chat is typed without accents) gets its accents from the syllable model.
    def compact_price(match: re.Match) -> str:
        if not _MONEY_CUE.search(part[:match.start()]):
            return match.group()
        return f"{int(match['millions']) * 1_000_000 + int(match['tail'].ljust(3, '0')) * 1000} đồng"

    part = _COMPACT_PRICE.sub(compact_price, part)
    return restore(_MONEY.sub(money, part), typed)


def normalize(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonblank tokenized chat text")
    safe_text(text)
    text = unicodedata.normalize("NFC", text)
    result, offset = [], 0
    for match in _PROTECTED.finditer(text):
        protected = match.group()
        compact_size = re.fullmatch(r"sz(\d{1,2})", protected)
        if compact_size:
            protected = "size " + compact_size[1]
        elif protected.casefold() == "d/c":
            protected = "địa chỉ"
        result.extend((_clean(text[offset:match.start()]), protected))
        offset = match.end()
    result.append(_clean(text[offset:]))
    canonical = "".join(result).strip()
    canonical = re.sub(r"(\bđịa chỉ\b[^.!?;]*?)\bsáng(?=\s+\d)", r"\1sang", canonical, flags=re.I)
    safe_text(canonical)
    return canonical
