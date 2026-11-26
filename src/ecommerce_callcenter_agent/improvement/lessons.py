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
