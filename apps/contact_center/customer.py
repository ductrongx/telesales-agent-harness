"""Customer demo surface: explicit chat session setup and call UI placeholder."""
from datetime import date
from html import escape

import streamlit as st

from .client import ApiClient
from .components import empty_state, safe_display
from .fixtures import CASES
from .mock_state import display_messages, ensure_case, request_staff, send_customer
from .state import create_conversation, finish_turn, prepare_turn

CHAT_CHANNELS = {"chat_fanpage": "Facebook", "zalo_oa": "Zalo"}
IDENTIFIER_FIELDS = {"chat_fanpage": "fb_id", "zalo_oa": "zalo_id"}
STATUS = {"ready": "Sẵn sàng hỗ trợ", "pending": "Đang xử lý", "unavailable": "Chưa thể kết nối",
          "completed": "Trợ lý AI", "failed": "Chưa xử lý được yêu cầu", "staff_owned": "Nhân viên đang phụ trách"}
MOCK_STATUS = {"idle": "Chưa mở phiên", "queued": "Đang chờ nhân viên tiếp nhận",
               "accepted": "Nhân viên đang hỗ trợ", "completed": "Phiên đã hoàn tất"}


def conversations() -> dict:
    """Keep API conversations separate from UI-only fixture/mock cases."""
    if "api_conversations" not in st.session_state:
        first = create_conversation("zalo_oa", date.today().isoformat(), {})
        first.label = "Phiên nháp · Chưa tạo"
        st.session_state["api_conversations"] = {first.id: first}
        st.session_state["customer_session_ready"] = False
    sessions = st.session_state["api_conversations"]
    if st.session_state.get("customer_selected_session") not in sessions:
        st.session_state["customer_selected_session"] = next(iter(sessions))
    return sessions


def _active_conversation() -> tuple[dict, object | None]:
    sessions = conversations()
    if not st.session_state.get("customer_session_ready", False):
        return sessions, None
    return sessions, sessions[st.session_state["customer_selected_session"]]


def _create_chat_session(sessions: dict, channel: str, identifier: str) -> None:
    kind = IDENTIFIER_FIELDS[channel]
    identifiers = {kind: identifier.strip()} if identifier.strip() else {}
    conversation = create_conversation(channel, date.today().isoformat(), identifiers)
    conversation.label = f"Phiên mới · {CHAT_CHANNELS[channel]}"
    sessions[conversation.id] = conversation
    st.session_state["customer_selected_session"] = conversation.id
    st.session_state["customer_session_ready"] = True
    st.rerun()


def _close_and_new_chat(sessions: dict) -> None:
    current = st.session_state.get("customer_selected_session")
    if current in sessions:
        del sessions[current]
    replacement = create_conversation("zalo_oa", date.today().isoformat(), {})
    replacement.label = "Phiên nháp · Chưa tạo"
    sessions[replacement.id] = replacement
    st.session_state["customer_selected_session"] = replacement.id
    st.session_state["customer_session_ready"] = False
    st.session_state.pop("customer_chat_identifier", None)
    st.rerun()


def chat_bubble(role: str, text: str) -> None:
    customer = role in {"user", "Khách hàng"}
    staff = role in {"staff", "Nhân viên"}
    label = "Bạn" if customer else ("Nhân viên" if staff else "Trợ lý AI")
    initial = "KH" if customer else ("NV" if staff else "AI")
    st.markdown(
        f'<div class="cc-message {"cc-message-customer" if customer else "cc-message-agent"}">'
        f'<div class="cc-avatar" aria-hidden="true">{initial}</div><div class="cc-message-body">'
        f'<div class="cc-message-author">{label}</div><div class="cc-message-text">{escape(text)}</div>'
        '</div></div>', unsafe_allow_html=True,
    )


def _send(client: ApiClient, conversation, payload: dict) -> None:
    with st.spinner("Trợ lý đang xử lý yêu cầu…"):
        result = client.message(payload)
    finish_turn(conversation, result)
    st.rerun()


def _chat_setup(sessions: dict, active) -> None:
    st.markdown('<div class="cc-session-setup-title">Thiết lập phiên chat</div>', unsafe_allow_html=True)
    st.caption("Chọn kênh và nhập ID rồi tạo phiên. Mỗi lần tạo cấp session ID mới.")
    with st.form("customer_chat_session_form"):
        channel_col, id_col, action_col = st.columns([1, 1.35, .9], vertical_alignment="bottom", gap="small")
        with channel_col:
            channel = st.selectbox("Kênh", list(CHAT_CHANNELS), format_func=CHAT_CHANNELS.get,
                                   key="customer_chat_channel")
        with id_col:
            identifier_label = "Facebook ID" if channel == "chat_fanpage" else "Zalo ID"
            identifier = st.text_input(identifier_label, type="password", key="customer_chat_identifier",
                                       help="Chỉ gửi khi tạo phiên; không hiển thị trong lịch sử.")
        with action_col:
            created = st.form_submit_button("Tạo phiên", type="primary", width="stretch")
    if created:
        _create_chat_session(sessions, channel, identifier)
    if active is None:
        st.caption("Chưa mở phiên. Tạo phiên để bật khung chat.")


def _call_tab() -> None:
    st.markdown('<div class="cc-session-setup-title">Tạo phiên call</div>', unsafe_allow_html=True)
    st.caption("Giao diện chuẩn bị cho hotline realtime. Hiện chưa có WebRTC/WebSocket hoặc voice backend.")
    with st.form("customer_call_session_form"):
        phone = st.text_input("Số điện thoại", placeholder="Nhập số điện thoại khách hàng", type="password")
        started = st.form_submit_button("Tạo phiên call", type="primary", width="stretch")
    if started and phone.strip():
        st.session_state["customer_call_phone_ready"] = True
    if st.session_state.get("customer_call_phone_ready"):
        st.info("Phiên call đã được tạo trên giao diện mô phỏng. Realtime audio chưa khả dụng.")
        st.button("Bắt đầu cuộc gọi", disabled=True, help="Chưa có realtime call backend.", width="stretch")
        st.button("Kết thúc cuộc gọi", disabled=True, help="Chưa có realtime call backend.", width="stretch")
    else:
        empty_state("Chưa có phiên call", "Nhập số điện thoại và tạo phiên để xem giao diện hotline realtime.")


def render(client: ApiClient, enabled: bool) -> None:
    preview_key = st.session_state.get("preview_case", "returning")
    mock_case = ensure_case(preview_key) if not enabled else None
    sessions, conversation = _active_conversation() if enabled else ({}, None)
    source = "API" if enabled else "MINH HOẠ · TƯƠNG TÁC"
    status = STATUS.get(conversation.status, "Trợ lý AI") if conversation else (
        MOCK_STATUS.get(mock_case["status"], "Trợ lý AI") if mock_case else "Chưa mở phiên")
    st.markdown('<div class="cc-customer-brand"><span class="cc-logo">S</span>'
                '<span>SudoCode<span class="cc-brand-caption">Tư vấn & chăm sóc khách hàng</span></span></div>',
                unsafe_allow_html=True)
    with st.container(border=True, key="customer-surface"):
        tabs = st.tabs(["Chat", "Call"])
        with tabs[0]:
            st.markdown(
                '<div class="cc-chat-heading"><div class="cc-heading-identity">'
                '<span class="cc-agent-mark" aria-hidden="true">AI</span><div>'
                '<h1>Trợ lý tư vấn</h1><p>' + escape(status) + '</p></div></div>'
                '<span class="source-badge">' + source + '</span></div>', unsafe_allow_html=True,
            )
            if enabled and conversation:
                st.caption(f'{CHAT_CHANNELS.get(conversation.channel, conversation.channel)} · {conversation.label}')
            elif enabled:
                _chat_setup(sessions, conversation)
            else:
                st.caption("Mock state dùng cho demo; không tạo session hoặc owner backend.")
            if not enabled:
                with st.container(border=True, key="mock-chat-channel"):
                    st.caption(f'Kênh demo hiện tại · {CASES[preview_key]["channel"]}')
            history_height = 315 if conversation or (not enabled and mock_case is not None) else 92
            with st.container(height=history_height, border=False, key="customer-history", autoscroll=True):
                if conversation:
                    messages = conversation.messages
                elif not enabled:
                    messages = CASES[preview_key]["conversation"] + display_messages(preview_key)
                else:
                    messages = []
                if not messages:
                    st.caption("Khung chat sẽ mở sau khi tạo phiên.")
                for message in messages:
                    chat_bubble(message["role"], message["text"])
            if conversation and conversation.error_message:
                st.error(safe_display(conversation.error_message))
            if conversation and conversation.pending is not None:
                st.caption("Tin nhắn chưa có kết quả. Thử lại giữ nguyên lượt gửi, không thêm tin nhắn trùng.")
                if st.button("Thử lại tin nhắn", type="primary", key=f"retry_{conversation.id}"):
                    _send(client, conversation, conversation.pending)
            staff_owned = ((conversation is not None and conversation.status == "staff_owned")
                           or (mock_case is not None and mock_case["status"] in {"accepted", "completed"}))
            if staff_owned:
                st.info("Nhân viên đang hỗ trợ. Tin nhắn được đồng bộ với workspace mô phỏng.")
            can_type = (conversation is not None and not staff_owned and conversation.pending is None) or (
                not enabled and mock_case is not None)
            prompt = st.chat_input(
                "Nhắn cho nhân viên…" if staff_owned else ("Bạn muốn được tư vấn điều gì?" if enabled else "Viết tin nhắn mô phỏng…"),
                disabled=not can_type,
                key=f"message_{conversation.id}" if conversation else f"preview_chat_input_{preview_key}", max_chars=8000,
            )
            if prompt and prompt.strip():
                if conversation is not None:
                    _send(client, conversation, prepare_turn(conversation, prompt))
                else:
                    send_customer(preview_key, prompt)
                    st.rerun()
            with st.container(horizontal=True, vertical_alignment="center", key="customer-actions"):
                if conversation is None and not enabled:
                    requested = mock_case["status"] in {"queued", "accepted", "completed"} if mock_case else False
                    if st.button("Đang chờ tiếp nhận" if requested else "Gặp nhân viên",
                                 icon=":material/support_agent:", disabled=requested,
                                 key=f"mock_handoff_{preview_key}"):
                        request_staff(preview_key)
                        st.rerun()
                elif conversation is not None and st.button("Đóng phiên & tạo phiên mới",
                                                            icon=":material/close:", key="close_customer_session"):
                    _close_and_new_chat(sessions)
                st.caption("Chế độ minh hoạ dùng mock state; không tạo ticket hoặc đổi owner backend." if not enabled else "Đóng phiên sẽ xoá lịch sử UI hiện tại và cấp session ID mới.")
        with tabs[1]:
            _call_tab()
    st.markdown('<div class="cc-customer-footer">SudoCode Contact Center · Hỗ trợ theo từng lượt hội thoại</div>', unsafe_allow_html=True)
