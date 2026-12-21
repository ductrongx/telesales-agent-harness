"""Canonical entity schema: types, enums, coercion and deterministic SKU resolution.

Single source of truth for the benchmark-scored entity slots. Kept aligned with
``dataset/generation/entity_contract.py`` so entity accuracy stays comparable, but
self-contained so the runtime never imports generation code. The extraction layer
feeds LLM output through :func:`coerce_entity_value` before an entity is accepted,
and through :func:`resolve_product_name_to_sku` to turn a spoken product mention
into a catalog ``sku`` without letting the model invent identifiers.
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------------------
# Canonical enums (must stay aligned with the ground-truth schema).
# ---------------------------------------------------------------------------

BLOCKERS = frozenset({
    "can hoi chong", "can hoi vo", "can hoi nguoi nha", "so sanh gia",
    "vuot ngan sach", "khong muon lap lai",
    "cho kiem tra ton kho", "can can nhac them",
})

#: Domain decision table mapping spoken Vietnamese objections to canonical codes.
#: Used by the extraction prompt so the model picks a SPECIFIC blocker instead of
#: defaulting to ``can can nhac them``.
BLOCKER_RULES = """Blocker là mã chuẩn cho lý do khách CHƯA chốt đơn — chỉ lấy từ LỜI KHÁCH,
không lấy từ lời agent/tóm tắt; không gán cho câu hỏi thông tin, hỏi phí, hỏi tồn kho, hỏi bảo hành.
Ưu tiên lượt khách CUỐI (nơi khách ngừng lại). Ánh xạ lời khách → mã:
- hỏi chồng / ông xã / anh nhà / "để em hỏi chồng" → can hoi chong
- hỏi vợ / bà xã / "trao đổi thêm với vợ" / "để vợ quyết" → can hoi vo
- hỏi người nhà / gia đình, chưa rõ là ai → can hoi nguoi nha
- so giá nơi khác / đối thủ / "bên kia rẻ hơn" / "để em so giá đã" → so sanh gia
- vượt ngân sách / "giá cao hơn dự tính" / "quá tầm tiền" → vuot ngan sach
- không muốn nói lại / "gọi lần thứ N" / "đã nói ở lần trước" / "không muốn khai lại" → khong muon lap lai
- chờ kiểm tra tồn kho / tài khoản / chứng nhận trước khi quyết → cho kiem tra ton kho
- chỉ "cân nhắc thêm" / "để suy nghĩ" KHÔNG nêu người hay lý do cụ thể → can can nhac them
Luôn chọn mã CỤ THỂ; "can can nhac them" chỉ khi không có người/lý do nào nêu ra."""

#: Objections: what the customer pushed back on, apart from what stops the decision.
#: ``dat_qua`` is BTC's own code (SAMPLE-02); the rest are the codes the team's scenarios use.
OBJECTIONS = frozenset({
    "dat_qua", "so_sanh_gia", "cho_xac_minh", "doi_qua_han", "chua_ro_bao_hanh",
    "chua_nhan_callback", "muon_chuyen_khoan",
})
OBJECTION_RULES = """Objection là mã chuẩn cho điều khách PHẢN ĐỐI/BĂN KHOĂN (khác blocker: blocker là lý do
chưa chốt). Chỉ lấy từ LỜI KHÁCH. Ánh xạ lời khách → mã:
- chê đắt / "sao bên em đắt hơn" / "giá cao quá" → dat_qua
- đem giá nơi khác ra so / "bên kia bán rẻ hơn" → so_sanh_gia
- chờ shop xác minh/kiểm tra một thông tin trước khi tin → cho_xac_minh
- đổi trả đã quá hạn mà vẫn muốn đổi → doi_qua_han
- chưa rõ / không tin chính sách bảo hành → chua_ro_bao_hanh
- trách shop hẹn gọi lại mà không gọi → chua_nhan_callback
- không muốn COD, muốn chuyển khoản → muon_chuyen_khoan
Một câu có thể vừa có blocker vừa có objection: "sao bên em đắt hơn… chị cân nhắc thêm" →
objection=dat_qua và blocker=so sanh gia (nếu khách nêu giá nơi khác) hoặc can can nhac them.
Khách nhờ shop kiểm tra/xác nhận một thông tin (thông số, chứng nhận, bảo hành, tồn kho, đơn)
rồi mới quyết → objection=cho_xac_minh VÀ blocker=cho kiem tra ton kho; ghi cả hai."""

#: How a code reads back to a person: the code's own words with their diacritics, so the
#: agent can repeat it (PB-01) and the words still match the code.
BLOCKER_LABELS = {
    "can hoi chong": "cần hỏi chồng", "can hoi vo": "cần hỏi vợ",
    "can hoi nguoi nha": "cần hỏi người nhà", "so sanh gia": "so sánh giá",
    "vuot ngan sach": "vượt ngân sách", "khong muon lap lai": "không muốn lặp lại",
    "cho kiem tra ton kho": "chờ kiểm tra tồn kho", "can can nhac them": "cần cân nhắc thêm",
}
OBJECTION_LABELS = {
    "dat_qua": "đắt quá", "so_sanh_gia": "so sánh giá", "cho_xac_minh": "chờ xác minh",
    "doi_qua_han": "đổi quá hạn", "chua_ro_bao_hanh": "chưa rõ bảo hành",
    "chua_nhan_callback": "chưa nhận cuộc gọi lại", "muon_chuyen_khoan": "muốn chuyển khoản",
}
#: How each code is *referred to* in speech, folded (no diacritics, lowercase). A code is
#: never spoken as itself ("can hoi chong", "chua_nhan_callback"); the agent says "chị hẹn
#: về hỏi chồng", "em xin lỗi vì chưa gọi lại cho chị". One pattern per code, written for
#: the meaning of the code, so any wording of it counts the same in every call. Used by the
#: CCR annotator to decide that a remembered blocker/objection was brought up again.
#:
#: Each pattern names the *objection or blocker itself*, not its topic: "em xác nhận đơn"
#: is not "waiting for verification", "máy bảo hành 24 tháng" is not "unsure about the
#: warranty". Folding merges words that must stay apart, so the patterns avoid them:
#: "đặt" (order) / "đắt" (dear) both fold to "dat"; "chống" (anti-) / "chồng" (husband)
#: to "chong"; "vỏ" (casing) / "vợ" (wife) to "vo".
_ASK_FAMILY = (r"\b(?:hoi|ban|trao doi|thong nhat|y kien|noi chuyen)(?: lai| them| not| qua)?"
               r"(?: (?:voi|cung|y))?(?: (?:ca|anh|chi|ong|ba))?")
CODE_SPEECH = {
    "can hoi chong": _ASK_FAMILY + r" (?:chong|ong xa|anh nha)\b"
                     r"|\b(?:ong xa|anh nha) (?:dong y|ok|dong thuan|chiu|quyet)",
    "can hoi vo": _ASK_FAMILY + r" (?:vo|ba xa)\b(?! (?:may|hop|ngoai|bao))"
                  r"|\b(?:ba xa|vo (?:anh|em|minh)) (?:dong y|ok|dong thuan|chiu|quyet)",
    "can hoi nguoi nha": _ASK_FAMILY + r" (?:nguoi nha|gia dinh|ca nha|moi nguoi|nha)\b",
    "so sanh gia": r"\bso sanh (?:gia|tong|chi phi|them)|\bso (?:gia|tong chi phi) (?:voi|ben|cho|noi)"
                   r"|\b(?:ben|shop|cua hang|noi) (?:kia|khac)\b[^.?!]{0,25}\b(?:gia|re|ban)\b|\bdoi thu\b",
    "vuot ngan sach": r"\b(?:vuot|qua|hon|ngoai) (?:ngan sach|tam tien|du tinh|muc (?:anh|chi|minh) tinh)"
                      r"|\b(?:trong|vua|hop) (?:ngan sach|tam tien)|\bngan sach (?:cua )?(?:anh|chi|minh|co|chu)",
    "khong muon lap lai": r"\b(?:khong can|khoi|khong phai) (?:noi|ke|khai|doc) lai"
                          r"|\b(?:lan|cuoc) (?:goi )?truoc (?:anh|chi|co|chu) (?:da )?(?:noi|bao) roi",
    "cho kiem tra ton kho": r"\b(?:cho|doi) (?:kiem tra|xac minh|ket qua)\b|\bdang cho\b[^.?!]{0,20}\bkiem tra"
                            r"|\bkiem tra (?:ton kho|xem con hang)",
    "can can nhac them": r"\bcan nhac\b|\bsuy nghi (?:them|lai|ky)\b"
                         r"|\bde (?:anh|chi|em|minh|co|chu) (?:tinh|nghi|xem) (?:them|lai)\b",
    "dat_qua": r"\bgia (?:hoi |kha |qua |van |con )?(?:cao|chat)\b|\bcao hon (?:ben|gia|muc|du tinh|so voi)"
               # "đắt hơn/quá", never "đặt hơn 2 máy" (order more than two).
               r"|\bdat (?:qua|hon)\b(?!\s*(?:\d|hang\b|don\b|mua\b)"
               r"|\s*(?:mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi) (?:may|cai|doi|chiec|bo|san pham|hop)\b)",
    "so_sanh_gia": r"\bso sanh (?:gia|tong|chi phi|them)|\bso (?:gia|tong chi phi) (?:voi|ben|cho|noi)"
                   r"|\b(?:ben|shop|cua hang|noi) (?:kia|khac)\b[^.?!]{0,25}\b(?:gia|re|ban)\b|\bdoi thu\b",
    "cho_xac_minh": r"\bxac minh\b|\b(?:cho|doi) (?:xac nhan|ket qua|thong tin|kiem tra)\b"
                    r"|\bket qua (?:kiem tra|xac minh)|\bchua (?:co thong tin|xac nhan duoc|kiem tra duoc)",
    "doi_qua_han": r"\bqua (?:han|thoi han) (?:doi|tra)|\bqua (?:7|bay) ngay\b|\bhet han (?:doi|tra)",
    "chua_ro_bao_hanh": r"\b(?:moc|dieu kien|thoi han|chinh sach|pham vi|cach) (?:tinh )?bao hanh"
                        r"|\bbao hanh (?:tinh tu|bao lau|nhu the nao|ra sao|o dau|rieng)",
    "chua_nhan_callback": r"\bchua (?:nhan duoc|duoc|thay|co ai) (?:cuoc )?(?:goi lai|lien he|goi)"
                          r"|\b(?:khong|chua) (?:ai |co ai )?(?:goi lai|lien he lai)\b|\b(?:lo|tre) hen\b"
                          r"|\bxin loi\b[^.?!]{0,40}\b(?:goi lai|lien he|cho doi|phai cho)",
    "muon_chuyen_khoan": r"\bchuyen khoan\b",
}

PAYMENTS = frozenset({"COD", "bank", "momo", "zalopay"})
COLORS = frozenset({"den", "trang", "xam", "navy", "be"})
CLOTHING_SIZES = frozenset({"S", "M", "L", "XL", "XXL"})

#: Closed set of benchmark-scored keys (generation contract).
BENCHMARK_KEYS = frozenset({
    "blocker", "budget_vnd", "bulky_fee_vnd", "color", "competitor_price_vnd",
    "delivery_days", "exchange_fee_vnd", "has_children", "in_stock",
    "min_free_ship_vnd", "order_id", "payment", "phone", "price_vnd",
    "promo_expiry", "return_days", "room_area_m2", "size_new", "size_old",
    "sku", "warranty_months",
})

_INT_SLOTS = frozenset({
    "budget_vnd", "bulky_fee_vnd", "competitor_price_vnd", "delivery_days",
    "delivery_fee_vnd", "discount_vnd", "exchange_fee_vnd", "min_free_ship_vnd",
    "payment_fee_vnd", "price_difference_vnd", "price_quoted_vnd", "price_vnd",
    "qty", "return_days", "total_vnd", "warranty_months",
})
_BOOL_SLOTS = frozenset({"has_children", "in_stock", "speaker_changed"})
_SIZE_SLOTS = frozenset({"size", "size_old", "size_new"})
#: Numeric slots that accept a positive real number (area in m²).
_NUMERIC_SLOTS = frozenset({"room_area_m2"})
# Identifier format is enforced only for benchmark-scored identifiers. Runtime
# code-like slots (promo_code, code, product_code) stay free-form and rely on
# the literal-evidence check in the extraction layer.
_ID_SLOTS = frozenset({"sku", "order_id"})

# ---------------------------------------------------------------------------
# Spoken/ASR/LLM surface -> canonical coercion.
# ---------------------------------------------------------------------------


def _fold(value: str) -> str:
    """Casefold and strip Vietnamese diacritics so 'đen' ~ 'den', 'cê ô đê' ~ 'ce o de'."""
    import unicodedata
    normalized = unicodedata.normalize("NFC", value.casefold())
    normalized = normalized.replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", normalized)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", stripped))


_COLOR_ALIASES = {
    "den": "den", "đen": "den", "màu đen": "den", "mau den": "den",
    "trang": "trang", "trắng": "trang", "màu trắng": "trang", "mau trang": "trang",
    "xam": "xam", "xám": "xam", "màu xám": "xam", "mau xam": "xam",
    "navy": "navy", "xanh navy": "navy",
    "be": "be", "màu be": "be", "mau be": "be", "kem": "be",
}

_PAYMENT_ALIASES = {
    "cod": "COD", "cê ô đê": "COD", "ce o de": "COD",
    "thanh toán khi nhận hàng": "COD", "trả tiền khi nhận hàng": "COD",
    "bank": "bank", "chuyển khoản": "bank", "ck": "bank",
    "momo": "momo", "mô mô": "momo",
    "zalopay": "zalopay", "zalo pay": "zalopay", "za lô pay": "zalopay",
}

_CLOTHING_ALIASES = {
    "em": "M", "mờ": "M", "m": "M",
    "eo": "L", "e lờ": "L", "el": "L", "l": "L",
    "ét": "S", "ét sờ": "S", "s": "S",
    "xl": "XL", "ích eo": "XL", "ích e lờ": "XL",
    "xxl": "XXL",
}

#: Lifespan/usage/warranty/parts cues that must NOT leak into return_days.
_RETURN_WINDOW_CUE = re.compile(r"đổi|trả|đổi trả|hạn đổi|đổi size|đổi màu", re.I)
_LIFESPAN_CUE = re.compile(
    r"tuổi thọ|thay|lõi|màng lọc|bảo hành|pin|dùng được|sử dụng được|sau \d", re.I)

_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*$")


# ---------------------------------------------------------------------------
# Coercion: return a canonical value, or None when the value is unusable.
# ---------------------------------------------------------------------------


def _lookup(mapping: dict[str, str], value: str) -> str | None:
    folded = _fold(value)
    for key, canonical in mapping.items():
        if _fold(key) == folded:
            return canonical
    return None


def normalize_color(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _lookup(_COLOR_ALIASES, value)


def normalize_payment(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _lookup(_PAYMENT_ALIASES, value)


def normalize_blocker(value: Any) -> str | None:
    if not isinstance(value, str) or value not in BLOCKERS:
        return None
    return value


def normalize_objection(value: Any) -> str | None:
    if not isinstance(value, str) or value not in OBJECTIONS:
        return None
    return value


def normalize_size(value: Any) -> int | str | None:
    """Shoe size -> positive int; clothing code -> canonical S/M/L/XL/XXL."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        stripped = value.strip()
        if re.fullmatch(r"\d{1,2}", stripped):
            return int(stripped)
        canonical = _lookup(_CLOTHING_ALIASES, stripped)
        if canonical:
            return canonical
        upper = stripped.upper()
        if upper in CLOTHING_SIZES:
            return upper
    return None


def normalize_int(name: str, value: Any) -> int | None:
    """Integer slots: positive unless the slot legitimately accepts zero."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if name in {"exchange_fee_vnd", "delivery_fee_vnd", "payment_fee_vnd", "bulky_fee_vnd"}:
        # Explicit free fees are meaningful zeroes; prices/durations stay positive.
        return value if value >= 0 else None
    return value if value > 0 else None


def normalize_numeric(name: str, value: Any) -> int | float | None:
    """Positive, finite real number slots (room_area_m2)."""
    import math
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0 or (isinstance(value, float) and not math.isfinite(value)):
        return None
    return value


def normalize_promo_expiry(value: Any) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        from datetime import date
        date.fromisoformat(value)
    except ValueError:
        return None
    return value


def normalize_identifier(name: str, value: Any, *, sku_reading_mode: str = "both") -> str | None:
    if name == "sku":
        from ecommerce_callcenter_agent.perception.sku_reading import normalize_sku_value
        return normalize_sku_value(value, sku_reading_mode)
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        return None
    return value


def coerce_entity_value(name: str, value: Any, *,
                        sku_reading_mode: str = "both") -> tuple[Any | None, str | None]:
    """Canonicalize a slot value. Returns ``(value, None)`` on success, else
    ``(None, reason)``. Never mutates the caller's value."""
    if name in _BOOL_SLOTS:
        return (value, None) if type(value) is bool else (None, "phải là boolean")
    if name in _INT_SLOTS:
        normalized = normalize_int(name, value)
        return (normalized, None) if normalized is not None else (
            None, f"{name} phải là số nguyên không âm/positive")
    if name in _NUMERIC_SLOTS:
        normalized = normalize_numeric(name, value)
        return (normalized, None) if normalized is not None else (
            None, f"{name} phải là số dương hữu hạn")
    if name in _SIZE_SLOTS:
        normalized = normalize_size(value)
        return (normalized, None) if normalized is not None else (
            None, f"{name} phải là số giày nguyên dương hoặc S/M/L/XL/XXL")
    if name == "color":
        normalized = normalize_color(value)
        return (normalized, None) if normalized is not None else (
            None, "color phải là den/trang/xam/navy/be")
    if name == "payment":
        normalized = normalize_payment(value)
        return (normalized, None) if normalized is not None else (
            None, "payment phải là COD/bank/momo/zalopay")
    if name == "blocker":
        normalized = normalize_blocker(value)
        return (normalized, None) if normalized is not None else (
            None, "blocker không thuộc bộ mã chuẩn")
    if name == "objection":
        normalized = normalize_objection(value)
        return (normalized, None) if normalized is not None else (
            None, "objection không thuộc bộ mã chuẩn")
    if name == "promo_expiry":
        normalized = normalize_promo_expiry(value)
        return (normalized, None) if normalized is not None else (
            None, "promo_expiry phải là YYYY-MM-DD")
    if name in _ID_SLOTS:
        normalized = normalize_identifier(name, value, sku_reading_mode=sku_reading_mode)
        return (normalized, None) if normalized is not None else (
            None, f"{name} phải là định danh, không phải mô tả")
    # Free-form slots (product_name, callback_at, decision_maker, ...) keep strings.
    if isinstance(value, str):
        return (value, None)
    return (None, "giá trị không phải chuỗi cho slot mở")


def return_days_reject(source_text: str) -> str | None:
    """Reject return_days whose evidence is a lifespan/usage/parts window rather
    than an explicit exchange/return eligibility window."""
    text = source_text or ""
    if _LIFESPAN_CUE.search(text) and not _RETURN_WINDOW_CUE.search(text):
        return "bằng chứng là tuổi thọ/thời gian dùng, không phải hạn đổi trả"
    return None


# ---------------------------------------------------------------------------
# Deterministic product mention -> catalog SKU resolution.
# ---------------------------------------------------------------------------


def catalog_candidates(text: str, top_k: int = 6) -> list[dict[str, object]]:
    """Ranked catalog SKU candidates for a spoken turn, for LLM-assisted resolution.

    Feeds the extraction prompt a short, deterministic candidate list so the model
    can disambiguate a mis-heard product mention (``EPX`` -> AirPure X) using context
    while being restricted to real catalog identifiers.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    from ecommerce_callcenter_agent.catalog.search import default_search
    return default_search().search(text, top_k=top_k)


def resolve_product_name_to_sku(name: str) -> str | None:
    """Map a spoken/product name to a catalog SKU, or ``None`` when ambiguous.

    Exact canonical names and brand/model aliases resolve before fuzzy scoring.
    A bare brand spanning several variants remains ambiguous; fuzzy matches need
    a decisive margin rather than guessing the top result.
    """
    if not isinstance(name, str) or not name.strip():
        return None
    from ecommerce_callcenter_agent.catalog.search import default_search, tokens
    search = default_search()
    query = " ".join(tokens(name))
    exact = set()
    for product in search.products:
        if product["name"].strip().casefold().startswith("combo"):
            continue
        canonical = " ".join(tokens(product["name"]))
        brand = " ".join(tokens(product["brand"]))
        # Drop category words only at the catalog's brand boundary. Match the
        # entire remaining model name, never a prefix such as bare "RunLite".
        brand_match = re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", canonical)
        alias = canonical[brand_match.start():] if brand_match else canonical
        if query == canonical or (alias != brand and query == alias):
            exact.add(product["sku"])
    if exact:
        return next(iter(exact)) if len(exact) == 1 else None
    results = search.search(name, top_k=8)
    # A spoken product name never refers to a "Combo ..." bundle; drop those so a
    # base product ("Spectra S1") is not shadowed by its bundle counterpart.
    results = [row for row in results
               if not row["name"].strip().lower().startswith("combo")]
    if not results:
        return None
    top = results[0]
    # A brand-only query such as "AirPure" returns several same-brand variants at
    # near-identical scores; require a decisive margin and a non-trivial score.
    if top["score"] < 0.8:
        return None
    if len(results) > 1 and results[1]["score"] >= 0.6 * top["score"]:
        return None
    return top["sku"]


__all__ = [
    "BENCHMARK_KEYS", "BLOCKERS", "BLOCKER_LABELS", "BLOCKER_RULES", "CLOTHING_SIZES", "COLORS",
    "OBJECTIONS", "OBJECTION_LABELS", "OBJECTION_RULES", "PAYMENTS",
    "catalog_candidates", "coerce_entity_value", "normalize_blocker", "normalize_objection",
    "normalize_color", "normalize_identifier", "normalize_int",
    "normalize_numeric", "normalize_payment", "normalize_promo_expiry",
    "normalize_size", "resolve_product_name_to_sku", "return_days_reject",
]
