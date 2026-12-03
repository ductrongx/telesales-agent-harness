"""The brief for a transfer the host starts (design 11.5): built from state, with no model.

When the playbook says a transfer is required, the model used to be asked to call
``handoff_transfer`` and write its brief, and sometimes did neither. Here the host builds the
brief from what it already knows and sends the call; the model's only job is to tell the
customer what happened.

``customer_phone`` and ``customer_name`` are left out on purpose: the tool node inserts the
verified ones, and refuses a brief that carries them itself.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

@lru_cache(maxsize=1)
def _btc_validator() -> Draft202012Validator:
    path = Path(__file__).resolve().parents[3] / "dataset/btc/schemas/handoff_brief.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def brief_schema_errors(brief: dict) -> list[str]:
    """Return field names only. Validation diagnostics can contain PII."""
    fields = set()
    for error in _btc_validator().iter_errors(brief):
        if error.validator == "required":
            fields.update(key for key in error.validator_value if key not in brief)
        else:
            fields.add(".".join(map(str, error.absolute_path)) or "brief")
    return sorted(fields)


def handoff_sentiment(state: dict) -> str | None:
    """Use explicit cues from the latest customer message. Omit uncertain labels."""
    from ecommerce_callcenter_agent.perception.intent import fold

    words = fold(current_customer_message(state) or "")
    patterns = (
        ("gian", r"(?<!khong )\b(?:rat gian|tuc gian|buc xuc|qua buc minh|khong the chap nhan)\b"),
        ("kho_chiu", r"(?<!khong )\b(?:kho chiu|khong hai long|doi (?:kha |qua )?lau|cho (?:kha |qua )?lau|mat kien nhan)\b"),
        ("hai_long", r"(?<!khong )\b(?:hai long|ung y lam|tu van rat tot)\b"),
        ("binh_thuong", r"\b(?:toi|minh|em|chi|anh) (?:van )?binh thuong\b"),
    )
    return next((label for label, pattern in patterns if re.search(pattern, words)), None)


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
MAX_QUESTION_CHARS = 200
#: Why the customer is being transferred, as the person taking over reads it.
REASON_LINE = {
    "cau_hoi_y_te": "Khách hỏi về an toàn/y tế, cần người chuyên môn",
    "khach_yeu_cau_gap_nguoi": "Khách yêu cầu gặp nhân viên",
    "ngoai_pham_vi_tai_lieu": "Khách đã liên hệ nhiều lần mà việc chưa được giải quyết",
}


def _money(value: int) -> str:
    return f"{value:,}".replace(",", ".") + "đ"


def _questions(words: str) -> list[str]:
    """The customer's questions, one per entry, each bounded: what the person must answer."""
    parts = [part.strip(" ,;") for part in re.split(r"(?<=[?])\s+|(?<=[.!])\s+", words)]
    asked = [part for part in parts if part.endswith("?")]
    return [part[:MAX_QUESTION_CHARS] for part in asked]


def _context(state: dict) -> list[str]:
    """What the host already knows about this conversation, one clause each."""
    from ecommerce_callcenter_agent.agent.checkout import checkout_view, tool_events

    clauses = []
    view = checkout_view(state)
    focus = view.get("focus") or {}
    if focus.get("name"):
        price = (view.get("quote") or {}).get("final_price_vnd")
        clauses.append(f"đang bàn {focus['name']}" + (f" (đã báo {_money(price)})"
                                                      if isinstance(price, int) else ""))
    for event in reversed(tool_events(state)):
        if event.get("name") == "order_status" and event.get("ok"):
            orders = (event.get("data") or {}).get("orders") or []
            if orders and isinstance(orders[0], dict) and orders[0].get("order_id"):
                order = orders[0]
                status = f", trạng thái {order['status']}" if order.get("status") else ""
                clauses.append(f"đơn {order['order_id']}{status}")
            break
    brief = state.get("call_brief") or {}
    last = brief.get("last_session") or {}
    if isinstance(last, dict) and last.get("summary"):
        clauses.append("lần trước: " + str(last["summary"]).rstrip("."))
    return clauses


def _summary(state: dict, reason: str, words: str) -> str:
    """Why, about what, and what the customer said: the person taking over starts here.

    The customer's words come last and trimmed: a summary that is only their sentence makes
    the person read the whole call again.
    """
    try:
        clauses = _context(state)
    except Exception:  # noqa: BLE001 - a brief is still sent with what is known
        clauses = []
    head = REASON_LINE.get(reason, "Khách cần nhân viên hỗ trợ")
    text = head + (": " + "; ".join(clauses) if clauses else "") + "."
    # What they asked, when they asked something: the opening of a long message is usually
    # a greeting or a recap, not the point.
    words = " ".join(_questions(words)) or words
    if words:
        room = MAX_SUMMARY_CHARS - len(text) - len(" Khách nói: «»")
        if room >= 40:
            quoted = words if len(words) <= room else words[:room - 1].rstrip() + "…"
            text += f" Khách nói: «{quoted}»"
    return text[:MAX_SUMMARY_CHARS]


def build_required_brief(state: dict, verdict: dict) -> dict:
    """The brief for a required transfer. ``verdict`` is ``classify_turn(...)["handoff"]``."""
    reasons = [str(r) for r in verdict.get("reasons") or []]
    reason = REASON_MAP.get(reasons[0], "khac") if reasons else "khac"
    words = " ".join((current_customer_message(state) or "").split())
    pending = [str(item) for item in (state.get("call_brief") or {}).get("open_questions") or []
               if isinstance(item, str) and item.strip()]
    # The tool node refuses a brief with no open question: a customer who made a request
    # rather than asking one leaves that request, bounded, as the question to resolve.
    questions = list(dict.fromkeys([*_questions(words), *pending])) \
        or ([words[:MAX_QUESTION_CHARS]] if words else [])
    return {
        "escalation_reason": reason,
        "escalation_reason_detail": ", ".join(reasons),
        "conversation_summary": _summary(state, reason, words),
        "open_questions": questions,
        "next_action": NEXT_ACTION.get(reason, DEFAULT_NEXT_ACTION),
        "channel": state.get("channel"),
    }
