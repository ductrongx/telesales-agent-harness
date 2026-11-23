"""Build the Vietnamese syllable language model that restores accents in chat text.

Counts syllables and syllable pairs from the Vietnamese prose already in this repository --
policy documents, the catalogue, the playbook, FAQ, the docs and the skills -- plus, when present, a
small seed of everyday chat sentences (``perception/data/colloquial_seed.txt``, not kept in the repo:
the built model is what ships). It never reads a test scenario or a
conversation set: the model is later measured on those sentences, and a model that had seen them
would only measure itself.

    uv run python -X utf8 scripts/dev/build_accent_lm.py

Output: ``src/ecommerce_callcenter_agent/perception/data/accent_lm.json.gz``
"""
from __future__ import annotations

import collections
import gzip
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "src/ecommerce_callcenter_agent/perception/data/accent_lm.json.gz"
SEED = ROOT / "src/ecommerce_callcenter_agent/perception/data/colloquial_seed.txt"

#: Vietnamese prose that is not a test set or a conversation set.
SOURCES = [
    "dataset/btc/policy/*.md",
    "dataset/btc/README.md",
    "dataset/btc/DIEU-CHINH-DE.md",
    "dataset/btc/GIAI-DAP-MENTOR.md",
    "docs/*.md",
    "docs/plans/*.md",
    "README.md",
    "BENCHMARK.md",
    "THIET-KE-KIEN-TRUC-HARNESS-MEMORY.md",
    "src/ecommerce_callcenter_agent/skills/*/SKILL.md",
]
CATALOG = "dataset/btc/catalog/products.json"
MIN_BIGRAM = 2
SEED_WEIGHT = 6

_LETTERS = re.compile(r"[^\W\d_]+", re.UNICODE)
_VN_MARKS = re.compile(r"[ăâêôơưđàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]")
_CODE_FENCE = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`[^`\n]*`|https?://\S+|\[[^\]]*\]\([^)]*\)")
_SENTENCE = re.compile(r"[.!?;:|\n]+")


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return text.replace("đ", "d")


def read_sources() -> list[str]:
    texts = []
    for pattern in SOURCES:
        for path in sorted(ROOT.glob(pattern)):
            raw = path.read_text(encoding="utf-8", errors="ignore")
            raw = _INLINE.sub(" ", _CODE_FENCE.sub(" ", raw))
            texts.append(raw)
    catalog = json.loads((ROOT / CATALOG).read_text(encoding="utf-8"))
    for product in catalog.get("products") or []:
        texts.append(str(product.get("name") or ""))
        attributes = product.get("attributes") or {}
        for value in attributes.values():
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, list):
                texts.extend(str(v) for v in value)
    return texts


def sentences(texts: list[str]):
    for text in texts:
        text = unicodedata.normalize("NFC", text)
        for part in _SENTENCE.split(text):
            words = [w.lower() for w in _LETTERS.findall(part)]
            # A Vietnamese sentence: at least one accented letter. Code, English and tables are not.
            if len(words) >= 2 and _VN_MARKS.search(" ".join(words)):
                yield words


#: Address terms: one slot in a sentence, so what is learned for one is shared by the others.
PRONOUNS = ["anh", "chị", "em", "mình", "bạn", "tôi", "cô", "chú", "bác"]
PRONOUN = "<P>"

#: The grammar of everyday shop chat, as sentence frames. Policy documents are written in the
#: third person, so "tôi", "chị" and "nhé" hardly occur in them; these frames put the address terms
#: and sentence-final particles in the positions customers use them. Frames are plain Vietnamese
#: usage, not taken from any test scenario.
FRAMES = [
    "{p} muốn hỏi một chút", "cho {p} hỏi", "{p} cần tư vấn thêm", "{p} đang quan tâm sản phẩm này",
    "{p} gọi lại sau nhé", "gọi lại cho {p} nhé", "báo lại cho {p} nhé", "nhờ {p} kiểm tra giúp",
    "{p} đã đặt hàng hôm trước", "{p} chưa nhận được hàng", "{p} chưa thấy ai gọi lại",
    "{p} thấy giá hơi cao", "{p} thấy sản phẩm này ổn", "{p} không cần nữa", "{p} có thể gọi lại không",
    "với {p} nhé", "{p} nghe máy được rồi", "{p} xin lỗi vì làm phiền", "cảm ơn {p} nhiều",
    "{p} hỏi lại một việc", "{p} ở thành phố", "giao về cho {p}", "gửi cho {p} thông tin",
    "{p} chốt cái này nhé", "{p} lấy cái này", "{p} đổi sang màu khác được không",
    "em ơi {p} hỏi chút", "dạ {p} nói đi ạ", "vâng {p} ơi", "{p} ơi cho {p} hỏi",
    "chưa thấy hàng về", "chưa thấy thông báo gì", "chưa thấy ai liên hệ", "mà chưa thấy",
    "mà đến giờ vẫn chưa nhận được", "đến nay vẫn chưa có", "đến giờ chưa có kết quả",
    "cái đó ấy", "phòng ngủ ấy", "cái này ấy", "thế thì được", "thế à", "vậy à", "à ra vậy",
    "ừ để xem", "ừ được rồi", "thôi để sau", "thôi cũng được", "luôn nhé", "thật không", "có thật không",
    "chắc không", "chạy êm không", "có ồn không", "ban đêm có ồn không", "chạy có êm không",
    "hôm qua gọi mà chưa thấy", "hôm trước hỏi rồi", "tuần trước đặt rồi", "lần trước tư vấn rồi",
    # An address term after the connectors that open a reply.
    "vậy {p} đặt luôn", "vậy {p} lấy cái này", "vậy {p} chốt nhé", "thế {p} lấy nhé", "thế thì {p} chốt",
    "ừ {p} đồng ý", "ừ vậy {p} đặt", "ok {p} lấy", "vâng {p} hiểu rồi", "dạ {p} cảm ơn",
    # Body and health words a buyer of goods for the home, a baby or sport brings up.
    "đau lưng", "đau đầu", "đau gối", "đau chân", "đau khớp", "đau bụng", "đau cổ", "đau vai", "bị đau",
    "thấy đau", "chữa đau", "giảm đau", "dị ứng", "mang thai", "bà bầu", "em bé", "trẻ sơ sinh", "bác sĩ",
    "uống thuốc", "bệnh viện", "sức khỏe", "an toàn cho bé",
    # Family, whom a buyer asks before deciding.
    "hỏi vợ", "hỏi chồng", "bàn với vợ", "bàn với chồng", "để {p} hỏi vợ", "để {p} hỏi chồng", "hỏi ông xã",
    "hỏi bà xã", "hỏi bố mẹ", "hỏi ý kiến gia đình", "người nhà", "vợ {p}", "chồng {p}", "con cái", "gia đình",
    # Particles, time and number words every chat uses.
    "nha {p}", "được không nha", "ok nha", "để {p} xem nha", "nhé {p}", "nhỉ {p}", "dạ vâng ạ",
    "sáng mai", "chiều mai", "tối mai", "ngày mai", "mai {p} gọi lại", "hôm nay", "hôm qua", "tuần sau",
    "tháng mười", "tháng mười một", "tháng mười hai", "ngày mười lăm", "ngày hai mươi", "ngày ba mươi",
    "mười giờ sáng", "mười giờ rưỡi", "ba giờ chiều", "hai giờ chiều", "tám giờ tối", "chín giờ sáng",
    "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín", "mười", "hai mươi", "ba mươi", "bốn mươi",
    "ở đâu", "ở nhà", "ở đó", "ở đây", "nhà ở", "ở xa", "ở gần", "ở trong", "ở ngoài",
    "nối máy cho {p}", "nối {p} với", "chuyển máy cho", "tức là", "nghĩa là", "{p} hiểu rồi",
    "báo {p} biết", "cho {p} biết", "để {p} hỏi", "để {p} xem", "{p} có hỏi", "{p} có hỏi hôm trước",
    "thông tin", "thông tin này", "đúng như", "đúng không", "đúng rồi", "nhận hàng", "nhận được",
    "con này", "con nào", "cái này", "cái nào", "chị còn", "còn hàng", "còn không", "mã giảm giá",
    "có mã", "mã này", "áp dụng", "không áp dụng", "kiểm tra mã", "chạy ban ngày", "chạy ban đêm",
    "giao về hà nội", "giao đến thành phố hồ chí minh", "ở hà nội", "ở đà nẵng", "nhận hàng ở nhà",
]
GRAMMAR_WEIGHT = 4


def count_into(words, uni, bi) -> None:
    prev = "<s>"
    prev_pronoun = False
    for word in words:
        uni[word] += 1
        bi[f"{prev}|{word}"] += 1
        pronoun = word in PRONOUNS
        if pronoun:
            uni[PRONOUN] += 1
            bi[f"{prev}|{PRONOUN}"] += 1
        if prev_pronoun:
            bi[f"{PRONOUN}|{word}"] += 1
        prev, prev_pronoun = word, pronoun
    bi[f"{prev}|</s>"] += 1
    if prev_pronoun:
        bi[f"{PRONOUN}|</s>"] += 1


def main() -> None:
    uni: collections.Counter = collections.Counter()
    bi: collections.Counter = collections.Counter()
    count = 0
    for words in sentences(read_sources()):
        count += 1
        count_into(words, uni, bi)
    if SEED.exists():
        seed = [line for line in SEED.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")]
        for _ in range(SEED_WEIGHT):
            for words in sentences(seed):
                count += 1
                count_into(words, uni, bi)
    frames = [frame.format(p=p) for frame in FRAMES for p in (PRONOUNS if "{p}" in frame else [""])]
    for _ in range(GRAMMAR_WEIGHT):
        for words in ([w for w in re.findall(r"[^\W\d_]+", f.lower())] for f in frames):
            if len(words) >= 2:
                count += 1
                count_into(words, uni, bi)
    model = {
        "sentences": count,
        "pronouns": PRONOUNS,
        "uni": dict(uni),
        "bi": {k: c for k, c in bi.items() if c >= MIN_BIGRAM},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, "wt", encoding="utf-8") as handle:
        json.dump(model, handle, ensure_ascii=False, separators=(",", ":"))
    print(f"{count} sentences, {len(uni)} syllables, {len(model['bi'])} bigrams -> {OUT} "
          f"({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
