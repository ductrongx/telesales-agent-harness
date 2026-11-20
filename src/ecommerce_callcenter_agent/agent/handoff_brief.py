"""The brief for a transfer the host starts (design 11.5): built from state, with no model.

When the playbook says a transfer is required, the model used to be asked to call
``handoff_transfer`` and write its brief, and sometimes did neither. Here the host builds the
brief from what it already knows and sends the call; the model's only job is to tell the
customer what happened.

``customer_phone`` and ``customer_name`` are left out on purpose: the tool node inserts the
verified ones, and refuses a brief that carries them itself.
"""
from __future__ import annotations

from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

#: Handoff verdict reason -> the schema's ``escalation_reason``.
REASON_MAP = {
    "safety_PB06": "cau_hoi_y_te",
    "customer_asked": "khach_yeu_cau_gap_nguoi",
    "customer_accepted_offer": "khach_yeu_cau_gap_nguoi",
    "repeat_unresolved": "ngoai_pham_vi_tai_lieu",
}

NEXT_ACTION = {
    "cau_hoi_y_te": ("Tư vấn viên chuyên môn trả lời câu hỏi an toàn/y tế của khách rồi tiếp tục "
                     "tư vấn sản phẩm."),
    "khach_yeu_cau_gap_nguoi": "Nhân viên liên hệ lại khách và tiếp tục từ bước đang dở.",
}
DEFAULT_NEXT_ACTION = "Nhân viên xem câu hỏi còn mở và liên hệ lại khách."
MAX_SUMMARY_CHARS = 300


def _summary(state: dict, words: str) -> str:
    try:
        from ecommerce_callcenter_agent.memory.episode_summary import summarize_session

        text = summarize_session(state).text
    except Exception:
        text = ""
    # The episode summary says what the session was about; when it has nothing to say, the
    # customer's own last words are the better record of why they are being transferred.
    if not text or text.endswith("không có nội dung đáng ghi nhận."):
        text = words
    return (text or "Khách cần nhân viên hỗ trợ.")[:MAX_SUMMARY_CHARS]


def build_required_brief(state: dict, verdict: dict) -> dict:
    """The brief for a required transfer. ``verdict`` is ``classify_turn(...)["handoff"]``."""
    reasons = [str(r) for r in verdict.get("reasons") or []]
    reason = REASON_MAP.get(reasons[0], "khac") if reasons else "khac"
    words = (current_customer_message(state) or "").strip()[:MAX_SUMMARY_CHARS]
    return {
        "escalation_reason": reason,
        "escalation_reason_detail": ", ".join(reasons),
        "conversation_summary": _summary(state, words),
        # The tool node refuses a brief with no open question, so a customer who made a
        # request rather than asking a question still leaves their words here.
        "open_questions": [words] if words else [],
        "next_action": NEXT_ACTION.get(reason, DEFAULT_NEXT_ACTION),
        "channel": state.get("channel"),
    }
