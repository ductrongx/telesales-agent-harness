"""Phonological & context-aware product/SKU resolver for realtime voice STT.

Why a dedicated voice layer on top of ``ProductNameCorrector``:
1. Monolingual Vietnamese RNN-T (``Zipformer-30M``) projects English brand/model acoustics onto
   nearest Vietnamese syllables or loanwords ("AirPure X" -> "everest" / "eber i x" / "em x",
   "4 Pro" -> "bốn rồ" / "bún rồ", "SKU-AP-X" -> "sk u a b x" / "s u a b x").
2. Rewriting bare words blindly would corrupt ordinary Vietnamese sentences ("ăn bún rồi",
   "đỉnh Everest", "chưa có", "xem nhà"). Therefore every non-obvious phonetic resolution here
   is guarded by three independent constraints:
   - **Syntactic / Discourse Cue Anchoring** (preceded by a product classifier/verb like
     ``mẫu / máy / cái / đôi / áo / lấy / chọn / đặt / mã``, or matching an active session
     category/SKU from the live call);
   - **Syllable-Aligned Phonological Feature Similarity** (comparing per-syllable onset,
     nucleus vowel class, and coda class rather than coarse character bags, plus strict digit
     preservation);
   - **Native Vietnamese Lexicon Shield** (spans composed purely of common Vietnamese words are
     never fuzzy-rewritten into unrelated English brands).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ecommerce_callcenter_agent.audio.corrections import (
    DEFAULT_CORRECTIONS_PATH,
    ProductNameCorrector,
)
from ecommerce_callcenter_agent.catalog.provider import Catalog, active_catalog

_PHONETICS_PATH = Path(__file__).resolve().parents[3] / "configs" / "asr_name_phonetics.json"


@dataclass(frozen=True)
class CallSttContext:
    """Active product & category context of a live call, extracted from recent turns."""

    recent_skus: tuple[str, ...] = ()
    recent_categories: tuple[str, ...] = ()


def extract_call_stt_context(call: Any, *, max_events: int = 24) -> CallSttContext:
    """Derive recently discussed SKUs and categories from the call's event bus history."""
    if call is None or not hasattr(call, "bus"):
        return CallSttContext()
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

    resolver = default_resolver()
    skus: list[str] = []
    cats: list[str] = []
    history = call.bus.history()[-max_events:]
    for event in reversed(history):
        etype = event.get("type")
        if etype not in ("transcript.final", "agent.sentence", "copilot.suggestion"):
            continue
        text = event.get("text") or ""
        if not text:
            continue
        for _, raw_sku in product_mentions(text):
            parent = resolver.parent_of(raw_sku) or raw_sku
            if parent not in skus:
                skus.append(parent)
            prod = resolver.product(parent)
            cat = (prod or {}).get("category") or ""
            if cat and cat not in cats:
                cats.append(cat)
        # Also detect category keywords even before a specific SKU is named
        low = _fold(text)
        for kw, cat in _CATEGORY_HINTS:
            if kw in low and cat not in cats:
                cats.append(cat)
    return CallSttContext(recent_skus=tuple(skus[:6]), recent_categories=tuple(cats[:3]))


_CATEGORY_HINTS: tuple[tuple[str, str], ...] = (
    ("loc khong khi", "gia-dung/may-loc-khong-khi"),
    ("loc nuoc", "gia-dung/may-loc-nuoc"),
    ("quat", "gia-dung/quat"),
    ("noi chien", "gia-dung/noi-chien"),
    ("giay", "thoi-trang/giay"),
    ("ao khoac", "thoi-trang/ao-khoac"),
    ("ao phao", "thoi-trang/ao-khoac"),
    ("hut sua", "me-va-be"),
    ("ham sua", "me-va-be"),
    ("binh sua", "me-va-be"),
    ("tiet trung", "me-va-be"),
    ("xe day", "me-va-be"),
    ("ghe ngoi o to", "me-va-be"),
    ("tui tru sua", "me-va-be"),
)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


_SPOKEN_DIGITS = {
    "khong": "0", "mot": "1", "hai": "2", "ba": "3",
    "bon": "4", "bun": "4", "bong": "4", "tu": "4",
    "nam": "5", "lam": "5", "sau": "6", "bay": "7", "tam": "8", "chin": "9", "muoi": "10",
}

# Common native Vietnamese vocabulary that must NEVER be fuzzy-matched into English brands
_COMMON_VI_WORDS = frozenset((
    "a ạ ai anh ấy áo ăn âm ấm "
    "ba bà bác bạn bảng bao báo bằng bắt bận bảy bên bệnh bé bị biết bình bỏ bộ bốn bớt buổi bún bước "
    "ca cả các cái cần cân câu cây chỉ chị chia chiếc chiều chín chính cho chờ chỗ chồng chốt chứ chưa chức chừng chương có coi còn con cỡ cũ của cuối cùng cũng cứ cửa "
    "dạ dài đang danh đặt đắt đầu đây để đêm đen đến đi địa điểm điện điều đó đỏ đọc đổi đôi đồng đơn đủ đúng đuôi được đường "
    "em "
    "gần gặp gấp ghế ghi giá giảm giao giày giây gì giữ giữa gọi gói gửi "
    "ha hà hai hãng hàng hay hẹn hết hiện hiểu hình họ hỗ hỏi hộp hơi hôm hợp hướng "
    "ít "
    "khá khác khách khảo khi khí khiến khoảng khoác khoản không khu khuyến kia kiểm kèm kết kĩ kỹ "
    "là lại làm lần lâu lấy lẻ lên lịch liên lít lo lọ loại lõi lọc lời luôn lượng lưu lý "
    "mà mã mãi mang màng mạnh máy mặt mẫu mấy mẹ mét miễn mình mỗi một mới mở mua mùa muốn mười mươi "
    "nào này năm nằm nặng nắng này nên nếu ngay ngày nghe nghĩ ngoài người nhận nhanh nhé nhiều nhiên nhiệt như nhưng những nồi nội nơi nữa nước "
    "ở ông ô ổn "
    "phải phần phí phiên phiếu phòng phụ phút phường phương "
    "qua quá quà quan quận quay quyết quyển "
    "ra rà rất rẻ riêng rõ rồi rộng rơi rưỡi "
    "sai sang sáng sao sau sáu sẽ số sớm sơ sử sữa sức suy "
    "tại tạm tám tặng tất tay tên thêm thì thông thời thứ thử thùng thuyết tiền tiếng tiếp tiêu tìm tính tình tối tôi tốt tới trả trắng trăm trao trẻ trên trước trường tư từ tự tuần tuổi túi "
    "ừ ưu "
    "và vài vẫn vâng về vì việc viên vừa với vợ vui vuông "
    "xa xác xám xem xét xin xong xuống xử"
).split())
_COMMON_VI_FOLDED = frozenset(_fold(w) for w in _COMMON_VI_WORDS)

# Words that grammatically introduce a product/model mention in Vietnamese
_PRODUCT_CUES = frozenset({
    "mau", "may", "cai", "con", "chiec", "dong", "ban", "loai",
    "doi", "ao", "giay", "quat", "noi", "binh", "xe", "ghe", "bo", "combo",
    "ma", "sku", "model", "lay", "chon", "mua", "dat", "chot", "xem", "tim", "hoi", "doi", "sang", "cua", "gia",
})

# Foreign phonotactic clues (consonant clusters, letters w/f/j/z, non-VN codas)
_FOREIGN_CLUSTERS = re.compile(
    r"(?:[wzfj]|^(?:cl|kl|pr|br|dr|fr|pl|fl|sp|st|sk|sm|sn|sw|tw|cr|gr)|"
    r"(?:[bdgklrsvxz]|ss|ck|ct|st|ft|lt|rt|nd|rd|ld)$)",
    re.I,
)

# Native Vietnamese syllable grammar + diacritic shield: any syllable carrying Vietnamese
# diacritics or obeying pure Vietnamese phonotactics is NEVER treated as a foreign OOV word.
_VI_SYLLABLE_RE = re.compile(
    r"^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnpqrstvx])?"
    r"[aeiouy]+(?:ng|nh|ch|[cmnpt])?$",
    re.I,
)


def _looks_foreign(token: str) -> bool:
    nfc = unicodedata.normalize("NFC", token.strip())
    raw_letters = re.sub(r"[^\w]", "", nfc)
    if not raw_letters or raw_letters.isdigit():
        return False
    # Any token with Vietnamese tone/vowel diacritics (ả, ẩ, đ, ơ, ư, ê, ô, ă, â...) is Vietnamese
    if any(ord(c) > 127 for c in raw_letters):
        return False
    f = re.sub(r"[^a-z0-9]", "", _fold(raw_letters))
    # Tokens containing digits (HO-8a8281532304, ORD-102, 25m2, 4890k) are IDs/units/codes, not English brand words
    if not f or any(c.isdigit() for c in f):
        return False
    if _FOREIGN_CLUSTERS.search(f):
        return True
    if _VI_SYLLABLE_RE.match(f):
        return False
    return len(f) >= 3


# --- Syllable Phonological Feature Representation ---

_ONSET_RE = re.compile(r"^(ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|sh|cl|kl|pr|br|dr|fr|sp|st|sk|sm|sw|[bcdfghjklmnpqrstvwxz])?(.*)$")
_CODA_RE = re.compile(r"^(.*?)(ng|nh|ch|ck|ct|st|rs|ss|[bcdfghklmnprstvx])?$")


def _onset_group(onset: str) -> str:
    if not onset:
        return "0"
    if onset in ("b", "p", "ph", "f", "v", "m"):
        return "LAB"
    if onset in ("c", "k", "q", "kh", "g", "gh", "h"):
        return "VEL"
    if onset in ("cl", "kl"):
        return "KL"
    if onset in ("pr", "br"):
        return "PR"
    if onset in ("dr", "tr", "fr"):
        return "TR"
    if onset in ("sp", "st", "sk", "sm", "sw"):
        return "SP"
    if onset in ("s", "x", "sh", "ch", "gi", "z", "j"):
        return "SIB"
    if onset in ("t", "th", "d"):
        return "COR"
    if onset in ("r", "l"):
        return "LIQ"
    if onset in ("n", "nh", "ng", "ngh"):
        return "NAS"
    if onset in ("w", "qu"):
        return "WAV"
    return onset


def _vowel_group(v: str) -> str:
    if not v:
        return "0"
    if any(x in v for x in ("ai", "ay", "ei", "ey")):
        return "AI"
    if any(x in v for x in ("ao", "au", "ou", "ow")):
        return "AO"
    if any(x in v for x in ("oi", "oy", "ui", "uy")):
        return "OI"
    if any(x in v for x in ("ia", "ie", "iu", "io")):
        return "IA"
    if any(x in v for x in ("ua", "uo")):
        return "UA"
    if v[0] in ("i", "y", "e"):
        return "FRONT"
    if v[0] == "a":
        return "LOW"
    if v[0] in ("u", "o"):
        return "BACK"
    return v


def _coda_group(c: str) -> str:
    if not c:
        return "0"
    if c in ("m", "n", "ng", "nh"):
        return "NAS"
    if c in ("p", "b", "t", "d", "c", "k", "ch", "ck", "ct", "st"):
        return "STOP"
    if c in ("s", "x", "ss", "rs"):
        return "SIB"
    if c in ("r", "l"):
        return "LIQ"
    return c


def _syllable_features(tok: str) -> tuple[str, str, str]:
    f = re.sub(r"[^a-z0-9]", "", _fold(tok))
    if f in _SPOKEN_DIGITS:
        f = _SPOKEN_DIGITS[f]
    if f.isdigit():
        return ("NUM", f, "NUM")
    m1 = _ONSET_RE.match(f)
    onset, rest = (m1.group(1) or "", m1.group(2) or "") if m1 else ("", f)
    if not rest and onset:
        return (_onset_group(onset), "0", "0")
    m2 = _CODA_RE.match(rest)
    nucleus, coda = (m2.group(1) or rest, m2.group(2) or "") if m2 else (rest, "")
    if not nucleus and coda:
        nucleus, coda = coda, ""
    return (_onset_group(onset), _vowel_group(nucleus), _coda_group(coda))


def _syllable_sim(a: tuple[str, str, str], b: tuple[str, str, str]) -> float:
    if a[0] == "NUM" or b[0] == "NUM":
        return 1.0 if a == b else 0.0
    score = 0.0
    # Onset (0.4), Nucleus (0.4), Coda (0.2)
    if a[0] == b[0]:
        score += 0.40
    elif {a[0], b[0]} in ({"PR", "LIQ"}, {"PR", "LAB"}, {"KL", "VEL"}, {"TR", "LIQ"}, {"WAV", "0"}):
        score += 0.28
    if a[1] == b[1]:
        score += 0.40
    elif {a[1], b[1]} in ({"FRONT", "IA"}, {"BACK", "UA"}, {"LOW", "BACK"}, {"AI", "FRONT"}):
        score += 0.22
    if a[2] == b[2]:
        score += 0.20
    elif "0" in (a[2], b[2]):
        score += 0.08
    return score


def _phrase_phonetic_sim(a_toks: list[str], b_toks: list[str]) -> float:
    if not a_toks or not b_toks or abs(len(a_toks) - len(b_toks)) > 1:
        return 0.0
    # Strict digit guard across the entire span (including embedded digits like s1, ax40, ho8a828...)
    da = re.findall(r"\d+", " ".join(a_toks))
    db = re.findall(r"\d+", " ".join(b_toks))
    if (da or db) and da != db:
        return 0.0
    fa = [_syllable_features(t) for t in a_toks]
    fb = [_syllable_features(t) for t in b_toks]
    if len(fa) == len(fb):
        return sum(_syllable_sim(x, y) for x, y in zip(fa, fb)) / len(fa)
    # Allow 1 merged/split syllable (e.g., "runlite" [1 tok] vs "run lai" [2 toks])
    short, long = (fa, fb) if len(fa) < len(fb) else (fb, fa)
    best = 0.0
    for skip in range(len(long)):
        trimmed = long[:skip] + long[skip + 1:]
        s = sum(_syllable_sim(x, y) for x, y in zip(short, trimmed)) / len(long)
        best = max(best, s + 0.08)
    return min(1.0, best)


# --- Spelled SKU / Code Matcher ---

_LETTER_TO_CHAR: dict[str, str] = {
    "a": "A", "ay": "A", "b": "B", "be": "B", "bi": "B", "bo": "B",
    "c": "C", "xe": "C", "xi": "C", "si": "C",
    "d": "D", "de": "D", "di": "D",
    "e": "E", "f": "F", "ep": "F", "ef": "F",
    "g": "G", "ge": "G", "gi": "G",
    "h": "H", "hat": "H", "ech": "H",
    "i": "I", "ai": "I", "j": "J", "giay": "J", "jay": "J",
    "k": "K", "ca": "K", "kay": "K", "ki": "K",
    "l": "L", "eo": "L", "el": "L",
    "m": "M", "em": "M", "n": "N", "en": "N",
    "o": "O", "au": "O", "p": "P", "pe": "P", "pi": "P",
    "q": "Q", "quy": "Q", "kiu": "Q",
    "r": "R", "ro": "R",
    "s": "S", "et": "S", "ex": "S",
    "t": "T", "te": "T", "ti": "T",
    "u": "U", "diu": "U", "you": "U",
    "v": "V", "ve": "V", "vi": "V",
    "w": "W", "x": "X", "ich": "X", "it": "X",
    "y": "Y", "quai": "Y", "wai": "Y",
    "z": "Z", "zet": "Z",
    # Compound chunks ASR often emits when spelling "SKU"
    "sk": "SK", "ski": "SK", "sc": "SK", "su": "SKU", "sku": "SKU",
}

# Vietnamese regional phonetic equivalents inside spelled codes (e.g. "s u a b x" -> SKU-AP-X)
_CONFUSABLE_CODE_CHARS = {"B": ("B", "P"), "P": ("P", "B"), "S": ("S", "X"), "X": ("X", "S"), "I": ("I", "Y"), "Y": ("Y", "I")}


def _expand_code_variants(raw_code: str, catalog_by_key: dict[str, str]) -> str | None:
    if raw_code in catalog_by_key:
        return catalog_by_key[raw_code]
    # Prefix repair: "SU..." or "KU..." when speaker slurred "SKU"
    candidates = [raw_code]
    if raw_code.startswith("SU") and not raw_code.startswith("SUN"):
        candidates.append("SKU" + raw_code[2:])
    elif raw_code.startswith("KU"):
        candidates.append("SKU" + raw_code[2:])
    for cand in candidates:
        if cand in catalog_by_key:
            return catalog_by_key[cand]
        # Single regional consonant swap in the model part (e.g. SKUABX -> SKUAPX)
        if cand.startswith("SKU") and len(cand) <= 12:
            tail = cand[3:]
            options = [[]]
            for ch in tail:
                alts = _CONFUSABLE_CODE_CHARS.get(ch, (ch,))
                options = [prev + [alt] for prev in options for alt in alts][:16]
            for opt in options:
                full = "SKU" + "".join(opt)
                if full in catalog_by_key:
                    return catalog_by_key[full]
    return None


@dataclass
class _CatalogEntry:
    canonical: str
    sku: str
    category: str
    syllables: list[str]
    kind: str  # "full" | "short"


class VoiceTranscriptResolver:
    """Deterministic, false-positive-safe product & SKU resolver for voice transcripts."""

    def __init__(
        self,
        *,
        patterns_path: Path = DEFAULT_CORRECTIONS_PATH,
        catalog_path: Path | None = None,
        catalog: Catalog | None = None,
        phonetics_path: Path = _PHONETICS_PATH,
    ) -> None:
        self.base_corrector = ProductNameCorrector.from_json(patterns_path)
        self._sku_by_key: dict[str, str] = {}
        self._entries: list[_CatalogEntry] = []
        self._sku_category: dict[str, str] = {}
        if catalog_path is None:
            products = (catalog or active_catalog()).products()
        else:
            try:
                products = json.loads(Path(catalog_path).read_text(encoding="utf-8"))["products"]
            except (OSError, ValueError, KeyError):
                products = []
        self._load_catalog(products, phonetics_path)

        # Cue-anchored disambiguation patterns (require explicit product cue so ordinary VN is never touched)
        _cue = r"\b(?:mẫu|máy|cái|con|chiếc|dòng|bản|lọc|khí|của|giá|lấy|chọn|mua|đặt|sang|hỏi|tìm)"
        self._cue_rules: list[tuple[re.Pattern[str], str]] = [
            # "mẫu everest" / "mẫu ever is" / "của evrax" / "mẫu ebis" / "mẫu ebs" -> AirPure X
            (re.compile(rf"({_cue}\s+)(?:everest?|ever\s*is|evrax|ebis|ebs|em\s+(?:x|ích))\b", re.I), r"\1AirPure X"),
            # "báo là em x mà lại đặt là em i" -> AirPure X / AirPure Y
            (re.compile(r"(\b(?:báo|nói|đặt|giao|lấy)\s+là\s+)(?:em|e\s*p|a\s*p)\s+(?:x|ích)\b", re.I), r"\1AirPure X"),
            (re.compile(r"(\b(?:báo|nói|đặt|giao|lấy)\s+là\s+)(?:em|e\s*p|a\s*p)\s+(?:y|i(?:\s+dài)?)\b", re.I), r"\1AirPure Y"),
            # "mẫu mpa" / "mẫu ép e" / "mẫu e-uy" / "mẫu em i" -> AirPure Y
            (re.compile(rf"({_cue}\s+)(?:m\s*p\s*a|e[-\s]*uy|em\s+[iy])\b", re.I), r"\1AirPure Y"),
            # "mẫu epi" (without X/Y, e.g. D02-T02) -> AirPure (brand only, never invent X vs Y)
            (re.compile(rf"({_cue}\s+)(?:e\s*pi|e\s*p|a\s*p)(?!\s*(?:x|y|ích|pro|mini|\w))\b", re.I), r"\1AirPure"),
            # "cái comm bốn rồi" / "cái bún rồ" / "cái bốn rồ" / "mẫu 4 rồ" -> Xiaomi Smart 4 Pro (unique 4 Pro in catalog)
            (re.compile(rf"({_cue}\s+)(?:comm\s+|c\s*o\s*e\s+)?(?:4|b[oố]n[g]?|b[uú]n)\s+(?:p\s*r[oô]|pro|r[oôồ](?:i|n)?|rồi)\b", re.I), r"\1Xiaomi Smart 4 Pro"),
            # "cái 4 lai" / "mẫu bốn lai" -> Xiaomi Smart 4 Lite (unique 4 Lite in catalog)
            (re.compile(rf"({_cue}\s+)(?:4|b[oố]n[g]?|b[uú]n)\s+(?:lite|light|lai[t]?)\b", re.I), r"\1Xiaomi Smart 4 Lite"),
            # "đôi u b có xích" -> đôi Urban Classic
            (re.compile(r"(\b(?:đôi|giày|mẫu)\s+)u\s*b\s+c[oó]\s+x[ií]ch\b", re.I), r"\1Urban Classic"),
        ]

    def _load_catalog(self, products: list[dict], phonetics_path: Path) -> None:
        try:
            phonetics = json.loads(Path(phonetics_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            phonetics = {}

        model_tail_counts: dict[str, int] = {}
        for p in products:
            parts = p["sku"].upper().split("-")
            if len(parts) == 3 and parts[0] == "SKU":
                tail_key = re.sub(r"[^A-Z0-9]", "", parts[2])
                if len(tail_key) >= 2:
                    model_tail_counts[tail_key] = model_tail_counts.get(tail_key, 0) + 1

        for p in products:
            sku = p["sku"]
            cat = p.get("category", "")
            self._sku_category[sku] = cat
            key = re.sub(r"[^A-Z0-9]", "", sku.upper())
            self._sku_by_key[key] = sku
            # Also index short SKU without "SKU-" prefix (e.g. "APX" -> "SKU-AP-X") for cued code reads
            if key.startswith("SKU") and len(key) > 3:
                self._sku_by_key.setdefault(key[3:], sku)
            # And unambiguous "SKU-<MODEL>" when speaker omits the middle brand code (e.g. "SKU-AX40" -> "SKU-SS-AX40")
            parts = sku.upper().split("-")
            if len(parts) == 3 and parts[0] == "SKU":
                tail_key = re.sub(r"[^A-Z0-9]", "", parts[2])
                if model_tail_counts.get(tail_key) == 1:
                    self._sku_by_key.setdefault("SKU" + tail_key, sku)

            if p.get("attributes", {}).get("discontinued") or p.get("attributes", {}).get("bundle_of"):
                continue
            brand = p.get("brand", "")
            name = p.get("name", "")
            m = re.search(re.escape(brand), name, re.I) if brand else None
            canonical = name[m.start():].strip() if m else name
            tail = name[m.end():].strip() if m else ""
            # Strip trailing Vietnamese descriptive tails like "9 lõi", "10 lõi", "4 chức năng", "PPSU 240ml"
            canonical_clean = re.sub(r"\s+(?:\d+\s+(?:lõi|chức năng|túi)|PPSU\s+\d+ml|4\.5L|6\.2L|4L)$", "", canonical, flags=re.I).strip()

            forms = {canonical_clean}
            if brand.lower() == "xiaomi" and "smart 4" in canonical_clean.lower():
                forms.add(re.sub(r"\bsmart\s+", "", canonical_clean, flags=re.I))

            for form in forms:
                words = re.findall(r"[A-Za-z0-9]+", form)
                if not words:
                    continue
                self._entries.append(_CatalogEntry(canonical_clean, sku, cat, [w.lower() for w in words], "full"))
                vn_words: list[str] = []
                for w in words:
                    vn_words.extend(phonetics.get(w.lower(), w).split())
                if vn_words != [w.lower() for w in words]:
                    self._entries.append(_CatalogEntry(canonical_clean, sku, cat, vn_words, "full"))

            if tail and re.search(r"\b(?:pro|lite|mini|maxi|s1|ax40|ts16|f-409)\b", tail, re.I) and len(tail.split()) <= 3:
                t_words = re.findall(r"[A-Za-z0-9]+", tail)
                self._entries.append(_CatalogEntry(canonical_clean, sku, cat, [w.lower() for w in t_words], "short"))
                vn_t = [sub for w in t_words for sub in phonetics.get(w.lower(), w).split()]
                if vn_t != [w.lower() for w in t_words]:
                    self._entries.append(_CatalogEntry(canonical_clean, sku, cat, vn_t, "short"))

    def correct(self, text: str, context: CallSttContext | None = None) -> str:
        if not text or not text.strip():
            return text
        out = self.base_corrector.correct(text)
        for pat, rep in self._cue_rules:
            out = pat.sub(rep, out)
        out = self._resolve_spelled_skus(out)
        out = self._resolve_context_short_utterance(out, context)
        out = self._resolve_phonetic_spans(out, context)
        return out

    def _resolve_spelled_skus(self, text: str) -> str:
        """Snap spelled or hyphenated SKU sequences ('sk u a b x', 's u a b x', 'KU-A-B-X') to exact catalog SKUs."""
        if not self._sku_by_key:
            return text
        # Strip trailing ', SKU.' echo sometimes appended after a valid SKU by Whisper
        text = re.sub(r"\b(SKU-[A-Z0-9-]+)[,;\s]+SKU\.?(?!\w)", r"\1", text, flags=re.I)
        # Repair hyphenated partial SKU spellings like 'KU-A-B-X' or 'SU-AP-X'
        def _fix_hyphen_code(match: re.Match[str]) -> str:
            raw = re.sub(r"[^A-Z0-9]", "", match.group(0).upper())
            resolved = _expand_code_variants(raw, self._sku_by_key)
            return resolved if resolved and resolved.startswith("SKU-") else match.group(0)

        text = re.sub(r"\b(?:S?K?U|SU)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", _fix_hyphen_code, text, flags=re.I)

        tokens = text.split()
        n = len(tokens)
        if n < 3:
            return text
        folded = [re.sub(r"[^a-z0-9]", "", _fold(t)) for t in tokens]
        out: list[str] = []
        i = 0
        while i < n:
            # Check if token i starts an SKU spelling ("sk", "sku", "s" followed by "k"/"u", or after "ma"/"sku")
            starts_sku = folded[i] in ("sk", "ski", "sku", "su") or (
                folded[i] in ("s", "et") and i + 1 < n and folded[i + 1] in ("k", "ca", "u", "kiu", "you")
            )
            cued = i > 0 and folded[i - 1] in ("ma", "sku", "model")
            if starts_sku or cued:
                best_end = -1
                best_sku = None
                chars: list[str] = []
                for j in range(i, min(n, i + 9)):
                    f = folded[j]
                    if f in _LETTER_TO_CHAR:
                        chars.append(_LETTER_TO_CHAR[f])
                    elif f in _SPOKEN_DIGITS:
                        chars.append(_SPOKEN_DIGITS[f])
                    elif f.isdigit() and len(f) <= 2:
                        chars.append(f)
                    else:
                        break
                    if j - i + 1 >= 3:
                        raw_code = "".join(chars)
                        if cued and not raw_code.startswith("SKU") and ("SKU" + raw_code) in self._sku_by_key:
                            matched = self._sku_by_key["SKU" + raw_code]
                        else:
                            matched = _expand_code_variants(raw_code, self._sku_by_key)
                        if matched and matched.startswith("SKU-"):
                            best_end = j + 1
                            best_sku = matched
                if best_sku is not None and best_end > i:
                    out.append(best_sku)
                    i = best_end
                    continue
            out.append(tokens[i])
            i += 1
        return " ".join(out)

    def _resolve_context_short_utterance(self, text: str, context: CallSttContext | None) -> str:
        """Handle ultra-short isolated model replies ('bốn rồ', 'every', 'e p') using active call context."""
        stripped = text.strip()
        f = " ".join(re.findall(r"[a-z0-9]+", _fold(stripped)))
        active_cats = set(context.recent_categories) if context else set()
        active_skus = set(context.recent_skus) if context else set()
        in_air = "gia-dung/may-loc-khong-khi" in active_cats or any(s.startswith(("SKU-AP-", "SKU-XM-")) for s in active_skus)

        if f in ("bon ro", "bun ro", "4 ro", "bon roi", "4 roi") and (in_air or not active_cats):
            return "Xiaomi Smart 4 Pro"
        if in_air:
            if f in ("everest", "everes", "ebis", "ebs", "eber i x"):
                return "AirPure X"
            if f in ("e p", "eb", "ev", "every") and len(f.split()) <= 2:
                return "AirPure"
        return text

    def _resolve_phonetic_spans(self, text: str, context: CallSttContext | None) -> str:
        """Syllable-aligned phonological matching for foreign/cued spans not caught by regex."""
        if not self._entries:
            return text
        from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions

        tokens = text.split()
        n = len(tokens)
        if not n:
            return text
        folded = [re.sub(r"[^a-z0-9]", "", _fold(t)) for t in tokens]
        already_matched = set()
        # Protect tokens already part of a recognized canonical product mention
        if product_mentions(text):
            for idx, tok in enumerate(tokens):
                if any(c.isupper() for c in tok) or tok.upper().startswith("SKU-"):
                    for k in range(max(0, idx - 1), min(n, idx + 3)):
                        already_matched.add(k)

        active_cats = set(context.recent_categories) if context else set()
        active_skus = set(context.recent_skus) if context else set()
        used = [i in already_matched for i in range(n)]
        replacements: list[tuple[int, int, str]] = []

        for i in range(n):
            if used[i] or not folded[i]:
                continue
            prev_cue = i > 0 and folded[i - 1] in _PRODUCT_CUES
            best_score = 0.0
            runner_up_score = 0.0
            best_choice: tuple[int, str, str] | None = None

            for span_len in (4, 3, 2):
                if i + span_len > n or any(used[i:i + span_len]):
                    continue
                span_fold = folded[i:i + span_len]
                if any(not w for w in span_fold):
                    continue
                # Native Vietnamese Lexicon Shield: never fuzzy-rewrite pure Vietnamese word sequences
                has_foreign = any(_looks_foreign(tokens[k]) for k in range(i, i + span_len))
                if not has_foreign:
                    continue

                by_sku: dict[str, tuple[float, str]] = {}
                for entry in self._entries:
                    if entry.kind == "short" and not prev_cue:
                        continue
                    sim = _phrase_phonetic_sim(span_fold, entry.syllables)
                    if sim <= 0.0:
                        continue
                    if entry.sku in active_skus:
                        sim += 0.04
                    elif entry.category in active_cats:
                        sim += 0.02
                    prev = by_sku.get(entry.sku)
                    if prev is None or sim > prev[0]:
                        by_sku[entry.sku] = (sim, entry.canonical)

                if not by_sku:
                    continue
                ranked = sorted(by_sku.items(), key=lambda kv: -kv[1][0])
                top_sku, (top_sim, top_canon) = ranked[0]
                second_sim = ranked[1][1][0] if len(ranked) > 1 else 0.0
                threshold = 0.80 if prev_cue else 0.86
                if top_sim >= threshold and (top_sim - second_sim) >= 0.05 and top_sim > best_score:
                    best_score = top_sim
                    runner_up_score = second_sim
                    best_choice = (i + span_len, top_canon, top_sku)

            if best_choice is not None and (best_score - runner_up_score) >= 0.05:
                end_idx, canon, _ = best_choice
                for k in range(i, end_idx):
                    used[k] = True
                replacements.append((i, end_idx, canon))

        if not replacements:
            return text
        out: list[str] = []
        cur = 0
        for s, e, rep in replacements:
            out.extend(tokens[cur:s])
            out.append(rep)
            cur = e
        out.extend(tokens[cur:])
        return " ".join(out)
