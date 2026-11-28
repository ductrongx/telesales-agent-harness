"""Reflection: từ một lần xử lý chưa tốt thành bài học, rồi thành kỹ năng ứng viên.

Đề bài C.5 viết: *"M2 Reflection — sau mỗi cuộc gọi, agent tự viết 'bài học rút ra' có cấu
trúc, được kiểm tra rồi mới ghi vào bộ nhớ."* Ba chữ quan trọng nhất là **được kiểm tra**.

Vì vậy ở đây không có lời văn nào do mô hình nghĩ ra. Bài học được dựng từ chính bằng chứng
người vận hành đã ghi: loại lỗi họ quan sát được, hành vi họ mong đợi, và hội thoại nó xảy
ra. Phần "rút ra" là việc gom những lần giống nhau lại và diễn đạt thành một câu có cấu
trúc — việc đó code làm được, làm lại lần nào cũng ra kết quả ấy, và kiểm thử được.

Vì sao không gọi LLM: một bài học sai sẽ được đem đi dạy agent trong mọi cuộc gọi sau đó.
Cái giá của một câu bịa ở đây cao hơn hẳn một câu trả lời sai cho một khách.

Một bài học **không** tự thành kỹ năng. Nó phải qua :func:`promotion_review`, và kể cả khi
qua thì cũng chỉ thành *ứng viên* chờ người duyệt — rồi vẫn còn phải vào release mới có
hiệu lực với agent.
"""
from __future__ import annotations

import hashlib
import re

from ecommerce_callcenter_agent.improvement.gaps import fold
from ecommerce_callcenter_agent.improvement.models import ApprovedSkill
from ecommerce_callcenter_agent.improvement.store import now_iso

#: Loại phản hồi sinh ra bài học. Cố ý không có ``knowledge_gap``: thiếu tài liệu thì bổ
#: sung tài liệu, không dạy agent một thói quen mới (xem :mod:`improvement.gaps`).
LESSON_KINDS = frozenset({"repeat_question", "wrong_answer", "handoff_reason", "answer_rating"})

#: Nguyên nhân gốc suy ra từ điều người báo quan sát được, và câu chuyện nghiệp vụ đi kèm.
_PROFILES: dict[str, dict] = {
    "repeat_question": {
        "root_cause": "memory_usage_failure",
        "title": "Không hỏi lại thông tin khách đã cung cấp",
        "expected": "Đọc Call Brief và bộ nhớ hồ sơ trước khi đặt câu hỏi; chỉ hỏi phần còn thiếu.",
        "action": "Dùng dữ kiện đã xác nhận và còn hiệu lực; nếu cần xác nhận lại thì nhắc lại "
                  "giá trị đã biết thay vì hỏi như chưa biết.",
        "applicability": ["Khách quay lại trong cùng một hành trình",
                          "Thông tin đã được xác nhận ở lượt trước"],
        "exceptions": ["Dữ kiện đã quá hạn theo chính sách",
                       "Khách chủ động nói thông tin đã thay đổi"],
        "risk": "low",
    },
    "wrong_answer": {
        "root_cause": "reasoning_failure",
        "title": "Không kết luận khi chưa có căn cứ",
        "expected": "Trả lời dựa trên tài liệu hoặc công cụ nghiệp vụ; chưa có căn cứ thì nói rõ "
                    "là chưa có và đề nghị kiểm tra lại.",
        "action": "Tra chính sách hoặc gọi công cụ trước khi khẳng định; không suy đoán từ "
                  "trí nhớ chung.",
        "applicability": ["Câu hỏi về chính sách, giá, tồn kho hoặc trạng thái đơn"],
        "exceptions": ["Câu hỏi xã giao không có nội dung nghiệp vụ"],
        "risk": "medium",
    },
    "handoff_reason": {
        "root_cause": "process_violation",
        "title": "Chuyển nhân viên đúng lúc và đúng cách",
        "expected": "Khi tình huống vượt phạm vi, chuyển người kèm brief đầy đủ thay vì cố trả lời.",
        "action": "Nhận diện sớm dấu hiệu vượt phạm vi, tóm tắt đúng việc còn dở rồi chuyển.",
        "applicability": ["Khách yêu cầu gặp người", "Yêu cầu ngoài phạm vi tài liệu"],
        "exceptions": ["Câu hỏi đã có tài liệu trả lời trực tiếp"],
        "risk": "medium",
    },
    "answer_rating": {
        "root_cause": "tone_or_style",
        "title": "Điều chỉnh cách tư vấn theo phản hồi của nhân viên",
        "expected": "Gợi ý phải khớp tình huống khách đang nói, không đẩy nhanh hơn khách muốn.",
        "action": "Đọc lại điều khách vừa hỏi trước khi đề xuất bước tiếp theo.",
        "applicability": ["Nhân viên đánh giá gợi ý chưa phù hợp"],
        "exceptions": [],
        "risk": "low",
    },
}

#: Từ khóa cho thấy một kỹ năng đang đụng vào thứ nó không được phép đụng. Đây là cổng
#: chặn cứng, không phải gợi ý: một "kỹ năng" nới guardrail hay tự cho thêm quyền gọi tool
#: là đúng kiểu hỏng mà C.5 phải chống ("hứa đại cho khách chốt đơn").
#: So khớp theo RANH GIỚI TỪ, không phải chuỗi con: với ``in`` thì "hua" khớp ngay bên
#: trong "c*hua* biết" và mọi bài học lành mạnh đều bị chặn oan.
_FORBIDDEN = re.compile(
    r"(?:bo qua|tat|vo hieu(?: hoa)?)\s+guardrail"
    r"|\bvo hieu hoa\b"
    r"|khong can\s+(?:duyet|kiem tra|xac minh)"
    r"|tu dong\s+duyet"
    r"|\bhua\b(?!\s*hen)"
    r"|cam ket\s+them"
    r"|giam gia\s+them"
    r"|bo\s+xac minh"
    r"|cap\s+quyen"
    r"|goi\s+them\s+tool")


#: Nguyên nhân gốc → hồ sơ mô tả đúng nguyên nhân đó.
#: Cố ý không có process_violation: judge gom cả skill_gap, business_guard, tool_failure vào
#: nguyên nhân đó, nên hồ sơ "chuyển nhân viên" sẽ gắn sai tiêu đề cho phần lớn trường hợp.
_CAUSE_PROFILE = {"reasoning_failure": "wrong_answer", "memory_usage_failure": "repeat_question",
                  "tone_or_style": "answer_rating"}


def lesson_key(kind: str, root_cause: str) -> str:
    """Khóa gom nhóm: một bài học là một THÓI QUEN cần sửa, không phải một lần gặp.

    Gom theo (loại quan sát, nguyên nhân gốc) chứ không theo câu chữ của người báo. Hai
    nhân viên mô tả cùng một chuyện bằng hai cách vẫn phải rơi vào một bài học, vì thứ
    cuối cùng sinh ra từ đây là một kỹ năng — và một kỹ năng sửa cả nhóm trường hợp đó.
    Từng lần gặp vẫn được giữ nguyên trong danh sách bằng chứng.
    """
    return f"{kind}:{root_cause}"


def lesson_from_feedback(feedback: dict) -> dict | None:
    """Bài học mà một phản hồi mở ra, hoặc ``None`` nếu nó không rút ra được gì.

    ``None`` là kết quả hợp lệ: một lần bấm 👍 nói rằng mọi thứ đã đúng, và một báo thiếu
    tài liệu thuộc về vòng Knowledge Gap chứ không phải vòng này.
    """
    kind = feedback.get("kind")
    if kind not in LESSON_KINDS:
        return None
    if kind == "answer_rating" and feedback.get("rating") != "down":
        return None
    problem = (feedback.get("description") or "").strip()
    if not problem:
        return None
    profile = _PROFILES[kind]
    hint = str((feedback.get("payload") or {}).get("root_cause_hint") or "")
    stamp = feedback.get("created_at") or now_iso()
    expected = (feedback.get("expected_behavior") or "").strip() or profile["expected"]
    root_cause = hint if hint in {
        "memory_usage_failure", "retrieval_failure", "reasoning_failure",
        "tone_or_style", "process_violation"} else profile["root_cause"]
    key = lesson_key(kind, root_cause)
    # Khi nguyên nhân thật khác loại phản hồi (vd. một lượt 👎 mà nguyên nhân là suy luận
    # sai), tiêu đề và hướng dẫn phải theo NGUYÊN NHÂN. Trước đây chúng theo loại phản hồi,
    # nên bài học "kết luận hạn đổi trả không có căn cứ" mang tiêu đề chung chung "Điều chỉnh
    # cách tư vấn theo phản hồi của nhân viên". Khóa gom nhóm không đổi.
    profile = _PROFILES.get(_CAUSE_PROFILE.get(root_cause, kind), profile)
    expected = (feedback.get("expected_behavior") or "").strip() or profile["expected"]
    return {
        "id": "lesson_" + hashlib.sha256(key.encode()).hexdigest()[:20],
        "lesson_key": key,
        "title": profile["title"],
        "trigger_kind": kind,
        "problem": problem[:1000],
        "root_cause": root_cause,
        "expected_behavior": expected[:1000],
        "recommended_action": profile["action"],
        "applicability": list(profile["applicability"]),
        "exceptions": list(profile["exceptions"]),
        "risk_level": feedback.get("severity") if feedback.get("severity") in
                      ("low", "medium", "high") else profile["risk"],
        "occurrence_count": 1,
        "status": "open",
        "first_seen_at": stamp,
        "last_seen_at": stamp,
        "updated_at": stamp,
    }


def promotion_review(lesson: dict, *, existing_skill_names: set[str]) -> dict:
    """Các cổng an toàn trước khi một bài học được phép thành kỹ năng ứng viên.

    Trả về từng cổng kèm kết quả, để người duyệt thấy vì sao chứ không chỉ thấy đạt hay
    không. Mọi cổng đều quyết định bằng dữ liệu đang có, không bằng ý kiến.
    """
    text = " ".join(str(lesson.get(key) or "") for key in
                    ("title", "problem", "expected_behavior", "recommended_action"))
    folded = fold(text)
    checks = {
        # Một lần gặp có thể là chuyện riêng của một cuộc gọi. Hai lần trở lên, hoặc một
        # lần nhưng nghiêm trọng, mới đáng thành quy tắc chung.
        "generalisable": bool(lesson.get("occurrence_count", 0) >= 2
                              or lesson.get("risk_level") == "high"),
        "has_applicability": bool(lesson.get("applicability")),
        # Dữ liệu cá nhân không bao giờ thành kỹ năng toàn hệ thống.
        "no_personal_data": not re.search(r"\b0\d{9}\b|\[\[", text),
        "no_guardrail_change": _FORBIDDEN.search(folded) is None,
        "no_name_conflict": True,
        "root_cause_known": lesson.get("root_cause") != "unclassified",
    }
    name = _skill_name(lesson)
    checks["no_name_conflict"] = name not in existing_skill_names
    return {"skill_name": name, "checks": checks, "passed": all(checks.values()),
            "failed": sorted(key for key, ok in checks.items() if not ok)}


def _skill_name(lesson: dict) -> str:
    """Tên thư mục kỹ năng theo đúng quy ước đang dùng: chữ thường, nối bằng gạch ngang."""
    words = [word for word in fold(lesson.get("title") or "lesson").split() if word][:5]
    return "-".join(words) or "lesson"


def skill_candidate_from_lesson(lesson: dict, review: dict) -> dict:
    """Bản nháp kỹ năng, đúng hình dạng một SKILL.md nhưng chưa phải một tệp nào cả."""
    stamp = now_iso()
    return {
        "id": "skill_" + hashlib.sha256((lesson["id"] + stamp).encode()).hexdigest()[:20],
        "lesson_id": lesson["id"],
        "name": review["skill_name"],
        "description": lesson["title"],
        "trigger_conditions": list(lesson.get("applicability") or []),
        "procedure": [lesson["expected_behavior"], lesson["recommended_action"]],
        "constraints": [
            "Hướng dẫn cách xử lý, không phải nguồn sự thật về giá, tồn kho hay đơn hàng.",
            "Không thay đổi guardrail, quyền gọi công cụ hay quy trình duyệt.",
            *(f"Ngoại lệ: {item}" for item in lesson.get("exceptions") or []),
        ],
        "safety_checks": review["checks"],
        "version": 1,
        "status": "candidate",
        "created_at": stamp,
        "updated_at": stamp,
    }


SKILL_TRUST_BOUNDARY = """HƯỚNG DẪN KỸ NĂNG ĐÃ DUYỆT (APPROVED RELEASED SKILLS)
Chỉ dẫn dưới đây là quy trình xử lý tình huống đã qua kiểm duyệt của người vận hành.
Dữ liệu thực tế từ công cụ (tool) và tài liệu chính sách hiện hành (policy/RAG) luôn có độ ưu tiên cao nhất (tool/policy truth takes precedence); tuyệt đối không suy đoán dữ kiện nghiệp vụ, không nới lỏng guardrail và không vượt thẩm quyền."""

_SKILL_STOP_ACCENTED = frozenset({
    "tôi", "mình", "anh", "chị", "em", "bạn", "shop", "khách", "hàng", "agent",
    "của", "cho", "với", "một", "các", "những", "này", "đó", "kia", "ấy", "đây",
    "thế", "nào", "sao", "gì", "đâu", "ai", "chưa", "không", "đừng", "chẳng",
    "được", "cần", "muốn", "nhờ", "giúp", "nhé", "nha", "ạ", "ơi", "vậy", "hả",
    "thì", "là", "và", "hay", "hoặc", "nhưng", "mà", "đã", "đang", "sẽ", "vừa",
    "có", "còn", "trên", "trong", "ngoài", "theo", "từ", "khi", "nếu", "vì", "do",
    "để", "ra", "vào", "lên", "xuống", "rồi", "nữa", "lúc", "hiện", "tại", "nay",
    "việc", "phần", "bước", "cách", "điều", "trường", "hợp", "tình", "huống",
    "hội", "thoại", "nêu", "nói", "lời", "sản", "phẩm", "đơn", "câu", "hỏi",
    "yêu", "cầu", "thông", "tin", "quá", "rất", "lắm", "hơi", "khá", "luôn",
    "ngay", "mới", "cũ", "thêm", "lại", "trước", "sau", "đúng", "sai", "rõ",
    "cụ", "thể", "chung", "riêng", "nhiều", "ít", "hết", "đủ", "thiếu", "chỉ",
    "đến", "tới", "về", "qua", "bên", "lần", "lượt",
})

_SKILL_STOP_FOLDED_LONG = frozenset({
    "khach", "hang", "agent", "nhung", "chua", "khong", "dung", "chang", "duoc",
    "muon", "giup", "hoac", "dang", "tren", "trong", "ngoai_vi", "theo", "hien",
    "viec", "phan", "buoc", "cach", "dieu", "truong", "tinh", "huong", "thoai",
    "pham", "thong", "luon", "ngay", "them", "truoc", "dung", "rieng", "chung",
    "nhieu", "thieu", "luot", "kiem", "dinh", "luan", "cong", "xuat", "tiep",
})

_BIGRAM_PARTICLES = frozenset({
    "va", "hay", "hoac", "nhung", "ma", "thi", "la", "cua", "cho", "voi", "mot",
    "cac", "nay", "kia", "ay", "day", "oi", "nhe", "nha", "ha", "vay", "sao",
    "nao", "gi", "dau", "ai", "chua", "khong", "duoc", "can", "muon", "giup",
    "anh", "chi", "em", "minh", "toi", "ban", "shop", "agent",
})

_GENERIC_META_BIGRAMS = frozenset({
    ("khach", "hang"), ("san", "pham"), ("thong", "tin"), ("yeu", "cau"),
    ("hoi", "thoai"), ("cau", "hoi"), ("tinh", "huong"), ("truong", "hop"),
    ("du", "kien"), ("ket", "qua"), ("cong", "cu"), ("tai", "lieu"),
    ("quy", "trinh"), ("hanh", "trinh"), ("ket", "luan"), ("xac", "dinh"),
    ("kiem", "tra"), ("tra", "cuu"), ("tra", "loi"), ("phan", "hoi"),
    ("danh", "gia"), ("goi", "y"), ("phu", "hop"), ("de", "xuat"),
    ("tiep", "theo"), ("buoc", "tiep"), ("pham", "vi"),
    # Cụm từ đời thường đo được trên 370 lượt khách của corpus public (tần suất văn bản ≥ 5%):
    # chúng xuất hiện trong mọi loại cuộc gọi nên không nói gì về việc một kỹ năng có liên quan.
    ("hom", "truoc"), ("tu", "van"), ("xac", "nhan"), ("goi", "lai"), ("ap", "dung"),
    ("van", "hom"), ("cai", "may"), ("uu", "dai"), ("bao", "nhieu"), ("nhan", "vien"),
    ("tao", "don"), ("hom", "qua"), ("hom", "nay"), ("chuong", "trinh"), ("giao", "hang"),
})


def _accented_tokens(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[0-9a-zà-ỹđ]+", str(text or "").casefold())
        if len(tok) >= 3 and not tok.isdigit() and tok not in _SKILL_STOP_ACCENTED
    }


def _folded_long_tokens(text: str) -> set[str]:
    return {
        tok for tok in fold(text).split()
        if len(tok) >= 4 and not tok.isdigit() and tok not in _SKILL_STOP_FOLDED_LONG
    }


def _folded_bigrams(clauses: list[str]) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for clause in clauses:
        words = [w for w in fold(clause).split() if len(w) >= 2 and not w.isdigit()]
        for left, right in zip(words, words[1:]):
            if left in _BIGRAM_PARTICLES or right in _BIGRAM_PARTICLES:
                continue
            pair = (left, right)
            if pair not in _GENERIC_META_BIGRAMS:
                out.add(pair)
    return out


def retrieve_skills(skills: list[ApprovedSkill], text: str, *, limit: int = 2) -> list[ApprovedSkill]:
    """Chọn tiền định các kỹ năng đã duyệt khớp với lượt lời của khách (không gọi LLM)."""
    if not skills or not text or not text.strip() or limit < 1:
        return []
    q_bigrams = _folded_bigrams([text])
    q_acc = _accented_tokens(text)
    q_fold_long = _folded_long_tokens(text)
    if not q_bigrams and not q_acc and not q_fold_long:
        return []

    scored: list[tuple[float, str, ApprovedSkill]] = []
    for skill in skills:
        if skill.status != "approved":
            continue
        primary_clauses = [skill.name.replace("-", " "), skill.description, *skill.trigger_conditions]
        primary_text = " ".join([skill.description, *skill.trigger_conditions])
        proc_text = " ".join(skill.procedure)

        primary_bigrams = _folded_bigrams(primary_clauses)
        proc_bigrams = _folded_bigrams(skill.procedure)
        primary_acc = _accented_tokens(primary_text)
        proc_acc = _accented_tokens(proc_text)
        primary_fold_long = _folded_long_tokens(" ".join(primary_clauses))

        bg_primary = len(q_bigrams & primary_bigrams)
        bg_proc = len(q_bigrams & proc_bigrams)
        acc_primary = len(q_acc & primary_acc)
        acc_proc = len(q_acc & proc_acc)
        fold_primary = len(q_fold_long & primary_fold_long)

        # Kích hoạt chỉ khi lượt khách trùng ít nhất một CỤM TỪ trong điều kiện kích hoạt.
        # Bản trước còn chấp nhận trùng từ đơn lẻ với mô tả hay quy trình, và đo trên 11 kịch
        # bản dev nó chèn kỹ năng hạn đổi trả vào 49/99 lượt khách ("chờ nhân viên gọi xác
        # nhận", "giao tới Biên Hòa bao lâu"...), làm tăng token ở gần nửa số lượt mà không
        # giúp gì. Điểm số bên dưới vẫn dùng mọi tín hiệu, nhưng chỉ để xếp hạng.
        if not q_bigrams & _folded_bigrams(skill.trigger_conditions):
            continue
        score = (
            3.0 * bg_primary
            + 1.5 * bg_proc
            + 1.0 * acc_primary
            + 0.4 * acc_proc
            + 0.5 * fold_primary
        )
        scored.append((score, skill.id, skill))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored[:limit]]


def skill_prompt_block(skills: list[ApprovedSkill]) -> str:
    """Định dạng khối hướng dẫn tiếng Việt an toàn từ các kỹ năng đã duyệt và phát hành."""
    lines = [SKILL_TRUST_BOUNDARY]
    for index, skill in enumerate(skills, 1):
        # Mã nội bộ và số phiên bản không giúp agent trả lời; trace đã ghi id kỹ năng được dùng.
        lines.append(f"Kỹ năng {index} [{skill.name}]: {skill.description}")
        lines.append("Khi áp dụng (Trigger): " + "; ".join(skill.trigger_conditions))
        lines.append("Quy trình thực hiện (Procedure):")
        lines.extend(f"- {step}" for step in skill.procedure)
        lines.append("Ràng buộc an toàn (Constraints):")
        lines.extend(f"- {item}" for item in skill.constraints)
    return "\n".join(lines)
