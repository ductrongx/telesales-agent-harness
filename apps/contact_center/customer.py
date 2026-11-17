"""Separate customer simulator, sharing backend conversations with the staff workspace."""
from datetime import date
from html import escape
from uuid import UUID

import streamlit as st

from .components import chat_bubble, channel_label, empty_state, status_badge
from .state import merge_messages, new_message, receipt_final, refresh_messages


#: Hotline is a simulated call: typed text from a known number, not audio.
CHANNELS = {"hotline": "Hotline (mô phỏng cuộc gọi)", "chat_fanpage": "Facebook", "zalo_oa": "Zalo"}
#: A call always arrives with the caller's number; a chat may not name its account.
REQUIRED = {"hotline"}
CONTACT = {"hotline": ("phone", "Số điện thoại gọi đến"),
           "chat_fanpage": ("fb_id", "Facebook ID (không bắt buộc)"),
           "zalo_oa": ("zalo_id", "Zalo ID (không bắt buộc)")}
SUGGESTIONS = ("Tôi muốn tìm sản phẩm phù hợp với nhu cầu.", "Tôi cần hỗ trợ về đơn hàng.",
               "Tôi muốn trao đổi với nhân viên tư vấn.")


def _canonical(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def _select(conversation_id):
    if st.session_state.get("customer_active_id") != conversation_id:
        st.session_state["customer_active_id"] = conversation_id
        st.session_state["customer_messages"] = []
        st.session_state["customer_conversation"] = {}
        st.session_state["customer_revision"] = 0
        st.session_state["customer_visible"] = 80
        st.session_state.pop("customer_pending", None)
        st.session_state.pop("customer_error", None)


def _send(client, conversation_id, payload):
    with st.spinner("Đang gửi và chờ phản hồi…"):
        result = client.send_customer(conversation_id, payload)
    if result.data and isinstance(result.data.get("message"), dict):
        rows = [result.data["message"]]
        if isinstance(result.data.get("agent_message"), dict):
            rows.append(result.data["agent_message"])
        st.session_state["customer_messages"] = merge_messages(st.session_state["customer_messages"], rows)
    st.session_state["customer_error"] = result.error_message
    if receipt_final(result):
        st.session_state.pop("customer_pending", None)
        if result.ok:
            st.session_state["customer_revision"] += 1


def _create(client):
    st.markdown('<div class="cc-eyebrow">BẮT ĐẦU TƯ VẤN</div><h1>Mình có thể hỗ trợ gì cho bạn?</h1>'
                '<p class="cc-page-subtitle">Tìm sản phẩm phù hợp, hỏi về đơn hàng hoặc tiếp tục câu chuyện lần trước.</p>',
                unsafe_allow_html=True)
    st.markdown('<div class="cc-journey"><span class="cc-step">Tư vấn sản phẩm</span>'
                '<span class="cc-step">Theo dõi đơn hàng</span><span class="cc-step">Hỗ trợ sau mua</span></div>',
                unsafe_allow_html=True)
    with st.container(border=True):
        channel = st.selectbox("Kênh liên hệ mô phỏng", list(CHANNELS), format_func=CHANNELS.get)
        field, label = CONTACT[channel]
        with st.form("customer-start"):
            contact = st.text_input(label, type="password", help="Chỉ dùng định danh được phép, không đưa thông tin cá nhân lên URL.")
            with st.expander("Ngày liên hệ cho kịch bản demo"):
                business_date = st.date_input("Ngày nghiệp vụ", value=date.today())
                st.caption("Đổi ngày để mô phỏng lần liên hệ khác. Đây không phải ngày hệ thống tự đoán.")
            started = st.form_submit_button("Bắt đầu trò chuyện", type="primary", width="stretch")
        if started and channel in REQUIRED and not contact.strip():
            st.error("Cuộc gọi hotline cần số điện thoại gọi đến.")
        elif started:
            with st.spinner("Đang mở phiên tư vấn…"):
                result = client.create_conversation(channel=channel, call_date=business_date.isoformat(),
                    identifiers={field: contact.strip()} if contact.strip() else {})
            if result.ok:
                conversation_id = _canonical(result.data["conversation"].get("id"))
                if conversation_id:
                    _select(conversation_id)
                    st.session_state["customer_conversation"] = result.data["conversation"]
                    st.query_params["conversation"] = conversation_id
                    st.rerun()
                else:
                    st.error("Dịch vụ chưa trả về mã phiên hợp lệ.")
            else:
                st.error(result.error_message or "Chưa mở được phiên tư vấn.")
    st.caption("Mỗi phiên được lưu tại backend. Không tạo lời tư vấn hoặc trạng thái bàn giao giả trên giao diện.")


@st.fragment(run_every="3s")
def _live_chat(client, conversation_id):
    result = client.get_conversation(conversation_id)
    if result.ok:
        st.session_state["customer_conversation"] = result.data
    else:
        st.warning(result.error_message or "Chưa cập nhật được trạng thái phiên.")
    rows, error = refresh_messages(client, conversation_id, st.session_state["customer_messages"])
    st.session_state["customer_messages"] = rows
    conversation = st.session_state["customer_conversation"]
    if error:
        st.warning(error)
    if not conversation:
        empty_state("Chưa tải được cuộc trò chuyện", "Kiểm tra kết nối hoặc mở phiên mới. Chưa có trạng thái hỗ trợ được xác nhận.")
        if st.button("Mở phiên khác"):
            st.query_params.pop("conversation", None)
            _select(None)
            st.rerun()
        return
    pending = st.session_state.get("customer_pending")
    if pending:
        incoming = next((row for row in rows if row.get("client_message_id") == pending["client_message_id"]), None)
        if incoming and any(row.get("in_reply_to") == incoming["id"] for row in rows):
            st.session_state.pop("customer_pending", None)
            st.session_state.pop("customer_error", None)
            st.session_state["customer_revision"] += 1
            pending = None
    closed = conversation.get("status") == "closed"
    owner = conversation.get("owner_type", "agent")
    title = "Nhân viên tư vấn" if owner == "staff" else "Trợ lý tư vấn"
    st.markdown(f'<div class="cc-page-heading"><div><h2>{title}</h2>'
                f'<span class="cc-page-subtitle">{escape(channel_label(conversation.get("channel")))}</span></div>'
                f'{status_badge(conversation)}</div>', unsafe_allow_html=True)
    if closed:
        st.info("Cuộc trò chuyện đã kết thúc. Nội dung vẫn được lưu để bạn xem lại.")
    elif owner == "queue":
        st.info("Yêu cầu đang chờ nhân viên tiếp nhận. Bạn vẫn có thể nhắn thêm thông tin.")
    elif owner == "staff":
        st.success("Nhân viên đã tiếp nhận và đang hỗ trợ bạn trong chính cuộc trò chuyện này.")
    else:
        st.caption("Bạn đang trao đổi với AI. Khi có nhân viên tiếp nhận, giao diện sẽ thông báo rõ.")
    visible = st.session_state.get("customer_visible", 80)
    if len(rows) > visible and st.button("Xem tin nhắn trước đó", key=f"customer-older-{conversation_id}"):
        st.session_state["customer_visible"] = visible + 80
        st.rerun(scope="fragment")
    with st.container(height=420, border=False, key="customer-history", autoscroll=True):
        if not rows:
            empty_state("Cuộc trò chuyện bắt đầu từ bạn", "Cho mình biết nhu cầu của bạn. Phản hồi chỉ hiển thị khi được hệ thống gửi về.")
        for row in rows[-visible:]:
            chat_bubble(row, customer_view=True)
    revision = st.session_state["customer_revision"]
    draft_key = f"customer-draft-{conversation_id}-{revision}"
    if not rows and not pending:
        for index, col in enumerate(st.columns(3)):
            if col.button(SUGGESTIONS[index], key=f"customer-topic-{index}", width="stretch"):
                st.session_state[draft_key] = SUGGESTIONS[index]
    if st.session_state.get("customer_error"):
        st.error(st.session_state["customer_error"])
    if pending:
        st.caption("Đang chờ xác nhận tin đã gửi. Nội dung và mã tin được giữ nguyên; không tạo lượt mới khi kiểm tra lại.")
        if st.button("Kiểm tra lại tin đã gửi", key=f"customer-retry-{conversation_id}"):
            _send(client, conversation_id, pending)
            st.rerun(scope="fragment")
    with st.form(f"customer-compose-{conversation_id}-{revision}", clear_on_submit=False):
        text = st.text_area("Tin nhắn của bạn", key=draft_key, height=90, max_chars=16000,
                            placeholder="Bạn đang cần tư vấn điều gì?", disabled=closed or bool(pending) or not conversation)
        submitted = st.form_submit_button("Gửi tin nhắn", icon=":material/send:", type="primary",
                                          disabled=closed or bool(pending) or not conversation, width="stretch")
    if submitted and text.strip():
        payload = new_message(text)
        st.session_state["customer_pending"] = payload
        _send(client, conversation_id, payload)
        st.rerun(scope="fragment")
    if st.button("Bắt đầu cuộc trò chuyện mới", icon=":material/add_comment:", disabled=bool(pending)):
        result = None if closed else client.close_conversation(conversation_id)
        if closed or result.ok:
            st.query_params.pop("conversation", None)
            _select(None)
            st.rerun()
        else:
            st.error(result.error_message or "Chưa kết thúc được phiên cũ. Lịch sử vẫn được giữ lại.")


def render(client, enabled=True):
    st.markdown('<div class="cc-customer-brand"><span class="cc-logo" aria-hidden="true">S</span>'
                '<span>SudoCode<span class="cc-brand-caption">Tư vấn mua hàng & chăm sóc khách hàng</span></span></div>'
                '<div class="cc-eyebrow">TRANG MÔ PHỎNG KHÁCH HÀNG</div>', unsafe_allow_html=True)
    if not enabled:
        empty_state("Chưa thể kết nối dịch vụ", "Cấu hình backend chưa hợp lệ. Không có hội thoại minh họa thay thế.")
        return
    raw = st.query_params.get("conversation")
    conversation_id = _canonical(raw)
    if raw and not conversation_id:
        st.error("Liên kết phiên chưa hợp lệ. Không dùng số điện thoại hoặc email làm mã phiên.")
        if st.button("Mở phiên tư vấn mới"):
            st.query_params.pop("conversation", None)
            _select(None)
            st.rerun()
        return
    _select(conversation_id)
    if conversation_id:
        with st.container(border=True, key="customer-surface"):
            _live_chat(client, conversation_id)
    else:
        _create(client)
    st.markdown('<div class="cc-customer-footer">Hội thoại được đồng bộ giữa bạn và nhân viên · Không phải dịch vụ gọi thoại trực tiếp</div>', unsafe_allow_html=True)
