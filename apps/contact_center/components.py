"""Shared product presentation; untrusted text is escaped and PII protected."""
from datetime import datetime
from html import escape

import streamlit as st

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


CHANNELS = {"web_chat": "Web chat", "chat_fanpage": "Facebook", "zalo_oa": "Zalo",
            "hotline": "Hotline", "other": "Kênh khác"}


def safe_display(value) -> str:
    return PIIVault().redact(str(value))


def channel_label(channel: str) -> str:
    return CHANNELS.get(channel, "Kênh khác")


def conversation_label(conversation: dict) -> str:
    customer = conversation.get("customer_ref")
    return f"Khách {safe_display(customer)}" if customer else f"Khách mới · {str(conversation.get('id', ''))[:6]}"


def status_label(conversation: dict) -> str:
    if conversation.get("status") == "closed":
        return "Đã kết thúc"
    owner = conversation.get("owner_type")
    if owner == "queue":
        return "Cần xác minh bàn giao" if conversation.get("handoff_status") == "unknown" else "Chờ tiếp nhận"
    return "Nhân viên hỗ trợ" if owner == "staff" else "AI đang tư vấn"


def status_badge(conversation: dict) -> str:
    tone = "gray" if conversation.get("status") == "closed" else {
        "agent": "blue", "queue": "amber", "staff": "green"}.get(conversation.get("owner_type"), "gray")
    return f'<span class="cc-badge cc-badge-{tone}">{escape(status_label(conversation))}</span>'


def page_header(title: str, subtitle: str, source: str = "DỮ LIỆU BACKEND") -> None:
    st.markdown(f'<div class="cc-page-heading"><div><h1 class="cc-page-title">{escape(title)}</h1>'
                f'<p class="cc-page-subtitle">{escape(subtitle)}</p></div>'
                f'<span class="cc-badge cc-badge-gray">{escape(source)}</span></div>', unsafe_allow_html=True)


def empty_state(title: str, description: str) -> None:
    st.markdown(f'<div class="cc-empty"><div class="cc-empty-mark" aria-hidden="true">S</div>'
                f'<h3>{escape(title)}</h3><p>{escape(description)}</p></div>', unsafe_allow_html=True)


def chat_bubble(message: dict, *, customer_view: bool = False) -> None:
    role = message.get("sender_type", "agent")
    label = {"customer": "Bạn" if customer_view else "Khách hàng", "agent": "Trợ lý AI",
             "staff": "Nhân viên tư vấn"}.get(role, "Hệ thống")
    initial = {"customer": "KH", "agent": "AI", "staff": "NV"}.get(role, "S")
    timestamp = ""
    try:
        timestamp = datetime.fromisoformat(message.get("created_at", "")).astimezone().strftime("%H:%M")
    except (ValueError, TypeError):
        pass
    st.markdown(
        f'<div class="cc-message cc-message-{escape(role)}"><div class="cc-avatar" aria-hidden="true">{initial}</div>'
        f'<div class="cc-message-body"><div class="cc-message-author">{label}'
        f'<span>{escape(timestamp)}</span></div><div class="cc-message-text">'
        f'{escape(str(message.get("content", "")) if role == "agent" else safe_display(message.get("content", "")))}</div></div></div>', unsafe_allow_html=True)


BRIEF_LABELS = {
    "escalation_reason": "Lý do chuyển nhân viên", "escalation_reason_detail": "Chi tiết",
    "conversation_summary": "AI đã trao đổi", "product_advised": "Sản phẩm đã tư vấn",
    "price_quoted_vnd": "Giá đã báo · lịch sử", "open_questions": "Việc cần làm rõ",
    "next_action": "Bước tiếp theo", "customer_name": "Khách hàng", "customer_phone": "Liên hệ",
    "generated_at": "Thời điểm lập brief", "facts_confirmed": "Thông tin đã ghi nhận",
}
REASONS = {
    "khach_yeu_cau_gap_nguoi": "Khách muốn trao đổi với nhân viên",
    "vuot_pham_vi": "Cần nhân viên xử lý ngoài phạm vi AI",
}


def _readable(value) -> str:
    if isinstance(value, list):
        return "\n".join(f"• {_readable(item)}" for item in value)
    if isinstance(value, dict):
        return "\n".join(f"{str(key).replace('_', ' ')}: {_readable(item)}" for key, item in value.items())
    return safe_display(value)


def render_brief(brief) -> None:
    if not isinstance(brief, dict) or not brief:
        st.caption("Chưa có brief được công bố từ agent. Không tự dựng lại từ trace.")
        return
    for key in ("escalation_reason", "conversation_summary", "next_action", "open_questions",
                "product_advised", "price_quoted_vnd", "facts_confirmed"):
        value = brief.get(key)
        if value is None or value == "" or value == [] or value == {}:
            continue
        st.caption(BRIEF_LABELS[key])
        if key == "price_quoted_vnd" and isinstance(value, (int, float)) and not isinstance(value, bool):
            st.text(f"{value:,.0f} ₫".replace(",", "."))
        else:
            st.text(REASONS.get(value, value) if key == "escalation_reason" and isinstance(value, str)
                    else _readable(value))
    extra = {key: value for key, value in brief.items() if key not in {
        "escalation_reason", "conversation_summary", "next_action", "open_questions",
        "product_advised", "price_quoted_vnd", "facts_confirmed"} and value is not None}
    if extra:
        with st.expander("Chi tiết bàn giao"):
            for key, value in extra.items():
                st.caption(safe_display(BRIEF_LABELS.get(key, key.replace("_", " "))))
                st.text(_readable(value))
