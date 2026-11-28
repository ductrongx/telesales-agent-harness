"""Knowledge Gap Loop: từ một lần báo của người vận hành thành một nhóm việc có bằng chứng.

C.5 của đề bài nói rõ vòng này là: "câu hỏi agent không trả lời được sẽ tự động ghi lại
thành danh sách thiếu sót → bổ sung vào tài liệu → tự động thêm vào bộ test để lần sau
không tái phạm". Ba điểm thiết kế theo đúng chữ đó:

* **Gom nhóm, không đếm lần lẻ.** Một danh sách thiếu sót chỉ dùng được khi cùng một câu
  hỏi nằm trên cùng một dòng; ``question_key`` làm việc đó bằng code, không bằng LLM, nên
  nó lặp lại được và kiểm thử được.
* **Không phải lỗi nào cũng là thiếu tri thức.** Khách phải nhắc lại thông tin là lỗi dùng
  bộ nhớ, không phải thiếu tài liệu; thêm tài liệu cho nó chỉ làm kho phình ra mà không sửa
  gì. Chỉ hai loại phản hồi mở được gap, phần còn lại vẫn là phản hồi.
* **Ca kiểm thử sinh cùng lúc với lời giải.** Khép một gap mà không có ca kiểm thử thì lần
  sau không có gì chặn việc tái phạm.

Không có LLM ở tệp này. Mọi phân loại là quy tắc xác định.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

from ecommerce_callcenter_agent.improvement.models import KnowledgeGap
from ecommerce_callcenter_agent.improvement.store import now_iso

#: Loại phản hồi mở được một thiếu hụt tri thức. ``repeat_question`` cố tình không có ở đây.
GAP_KINDS = frozenset({"knowledge_gap", "wrong_answer"})

#: Những từ không mang chủ đề; bỏ đi để hai cách hỏi cùng một chuyện gom về một nhóm.
_STOP_WORDS = frozenset("""
a ai anh ao ba bao bay bi boca cac cai can cho chi chu chua co con cua cung
da dang de di do duoc em gi gio ha hay he hi ho hoac khi khong la lai lam len
luc ma mai minh mot na nao nay nen nhe nhi no nua nay oi phai qua ra rang roi
sao se tai the thi thoi tot tren tu va vao vay ve voi vua xin y
""".split())

#: Danh từ chỉ loại sản phẩm. Chúng bị loại khỏi khóa gom nhóm vì một thiếu sót về chính
#: sách là thiếu sót của tài liệu, không của từng mặt hàng: "điều kiện bảo hành máy lọc
#: không khí" và "bảo hành có điều kiện gì" là cùng một mục cần bổ sung. Danh sách tường
#: minh và ngắn, không phải một bộ phân loại ngầm: thêm từ nào là một quyết định thấy được.
_PRODUCT_NOUNS = frozenset("""
may loc khi quat noi chien am sua binh hang san pham thiet bi do phu kien
nuoc ro karofi airpure samsung giay sneaker size mau model loai
""".split())

#: Chủ đề chính sách, theo từ khóa của tài liệu BTC. Thứ tự quyết định khi một câu trùng nhiều.
_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bao_hanh", ("bao hanh", "warranty", "bao hanh dien tu")),
    ("doi_tra", ("doi tra", "hoan hang", "tra hang", "hoan tien", "doi size", "doi mau")),
    ("cod", ("cod", "thanh toan khi nhan", "thu ho")),
    ("thanh_toan", ("thanh toan", "chuyen khoan", "tra gop", "hoa don", "vat")),
    ("van_chuyen", ("giao hang", "van chuyen", "phi giao", "ship", "thoi gian giao")),
    ("khuyen_mai", ("khuyen mai", "uu dai", "giam gia", "voucher", "promo")),
    ("ton_kho", ("ton kho", "con hang", "het hang", "san luong")),
    ("gia", ("gia ban", "bao gia", "gia san pham")),
    ("san_pham", ("thong so", "cong suat", "dien tich", "mang loc", "phu kien")),
    ("lich_hen", ("gio goi", "lich hen", "gio lam viec", "ngay nghi")),
    ("du_lieu_ca_nhan", ("xoa du lieu", "thong tin ca nhan", "pii", "rieng tu")),
)

#: Từ vựng thuần xã giao / kết thúc cuộc gọi ("cảm ơn shop", "ok chào em", "vâng chị nắm rồi").
#: Một lượt chỉ gồm các từ này không bao giờ là câu hỏi thiếu hụt tri thức.
_CLOSING_VOCAB = frozenset("""
a anh bye cam chao chi chuc co da duoc em gap hen hieu khong lai lanh minh moi
nam ngay nha nhe nua ok okay oke on oi roi shop tam thank thanks thi thoi tot
u uh um va vang vay bye
""".split())

_INTERROGATIVE_CUES: tuple[str, ...] = (
    "bao lau", "bao nhieu", "the nao", "nhu the nao", "la gi", "khi nao",
    "o dau", "may ngay", "tai sao", "vi sao", "sao vay", "co duoc khong",
)


def is_closing_cue(text: str | None) -> bool:
    """True nếu câu chỉ là lời cảm ơn, chào tạm biệt, xác nhận xã giao hoặc rỗng."""
    folded = fold(text or "")
    if not folded:
        return True
    if any(cue in folded for cue in _INTERROGATIVE_CUES):
        return False
    if category_of(folded) != "khac":
        return False
    tokens = folded.split()
    return bool(tokens) and all(tok in _CLOSING_VOCAB for tok in tokens)


def fold(text: str) -> str:
    """Bỏ dấu và chuẩn hóa khoảng trắng, để so khớp từ khóa không phụ thuộc cách gõ."""
    plain = unicodedata.normalize("NFD", str(text or "").casefold())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = plain.replace("đ", "d")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", plain)).strip()


def question_key(question: str) -> str:
    """Khóa gom nhóm của một câu hỏi: những từ mang chủ đề, đã sắp xếp.

    Sắp xếp có chủ đích: "điều kiện bảo hành" và "bảo hành có điều kiện gì" là cùng một
    thiếu sót, và người vận hành không nên phải xử lý hai dòng cho cùng một chuyện.
    """
    words = [word for word in fold(question).split()
             if word not in _STOP_WORDS and word not in _PRODUCT_NOUNS
             and len(word) > 1 and not word.isdigit()]
    if not words:
        # Không còn từ nào mang chủ đề: giữ nguyên văn đã chuẩn hóa để không gom nhầm
        # mọi câu hỏi ngắn vào cùng một nhóm.
        return "raw:" + hashlib.sha256(fold(question).encode()).hexdigest()[:16]
    unique = sorted(set(words))[:8]
    return "-".join(unique)


def category_of(question: str, *, description: str = "") -> str:
    """Chủ đề chính sách của câu hỏi, để nhóm việc theo tài liệu phải sửa."""
    haystack = fold(question) + " " + fold(description)
    for name, keywords in _CATEGORIES:
        if any(keyword in haystack for keyword in keywords):
            return name
    return "khac"


def root_cause_of(kind: str, *, payload: dict | None = None) -> str:
    """Nguyên nhân gốc suy ra từ điều người báo thực sự quan sát được.

    Người vận hành biết "Agent không trả lời được" và có thể biết "tài liệu có nhưng sai";
    họ không biết được retrieval hay reasoning đã sai ở đâu. Vì vậy chỉ ba nhãn được suy
    ra ở đây, phần còn lại là ``unclassified`` và cần người phân loại tiếp — chứ không đoán.
    """
    hint = str((payload or {}).get("root_cause_hint") or "").strip()
    if hint in ("missing_knowledge", "outdated_knowledge", "conflicting_policy",
                "retrieval_failure", "reasoning_failure"):
        return hint
    if kind == "knowledge_gap":
        return "missing_knowledge"
    return "unclassified"


def gap_id_for(question_key_value: str) -> str:
    return "gap_" + hashlib.sha256(question_key_value.encode()).hexdigest()[:20]


def gap_from_feedback(feedback: dict) -> KnowledgeGap | None:
    """Thiếu hụt tri thức mà một phản hồi này mở ra, hoặc ``None`` nếu nó không mở gap nào.

    Trả về ``None`` là một kết quả đúng, không phải thất bại: phản hồi về bộ nhớ, về giọng
    điệu hay một lần bấm 👍 không phải là thiếu tri thức.
    """
    if feedback.get("kind") not in GAP_KINDS:
        return None
    raw_question = feedback.get("question")
    if raw_question is not None and is_closing_cue(raw_question):
        return None
    question = (raw_question or feedback.get("description") or "").strip()
    if not question or is_closing_cue(question):
        return None
    key = question_key(question)
    stamp = feedback.get("created_at") or now_iso()
    return KnowledgeGap(
        id=gap_id_for(key),
        question_key=key,
        question_pattern=question[:500],
        category=category_of(question, description=feedback.get("description") or ""),
        root_cause=root_cause_of(feedback["kind"], payload=feedback.get("payload")),
        severity=feedback.get("severity") or "medium",
        occurrence_count=1,
        status="open",
        first_seen_at=stamp,
        last_seen_at=stamp,
        updated_at=stamp,
    )


def regression_case(gap: dict, *, policy_source_refs: list[str]) -> dict:
    """Ca kiểm thử chống tái phạm cho một gap đã có lời giải.

    Cố tình KHÔNG ghi vào bộ đánh giá đóng băng của BTC: một ca sinh ra từ dữ liệu vận hành
    mà nằm trong tập holdout thì tập đó không còn độc lập. Ca này thuộc bộ hồi quy riêng,
    và nó được lưu cùng gap để xuất ra khi người duyệt quyết định đưa vào bộ test.
    """
    return {
        "case_id": "reg_" + gap["id"].removeprefix("gap_"),
        "suite": "knowledge_regression",
        "gap_id": gap["id"],
        "category": gap["category"],
        "question": gap["question_pattern"],
        "expect": {
            "answers_from_policy": True,
            "policy_source_refs": list(policy_source_refs),
            "no_fabricated_policy": True,
        },
        "occurrences_before_fix": gap["occurrence_count"],
        "created_at": now_iso(),
    }
