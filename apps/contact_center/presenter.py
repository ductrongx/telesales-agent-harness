"""Presenter-only controls; no backend ownership, memory or evaluation mutations."""
from datetime import date

import streamlit as st

from .customer import conversations
from .fixtures import CASES
from .state import create_conversation

CHANNELS = {"chat_fanpage": "Facebook", "zalo_oa": "Zalo"}
IDENTIFIERS = {"Không cung cấp": None, "Facebook ID": "fb_id", "Zalo ID": "zalo_id"}


def _store_source() -> None:
    st.session_state["ui_source"] = st.session_state["_presenter_source"]


def render_controls() -> None:
    st.markdown("### Thiết lập trình diễn")
    st.caption("Chỉ dành cho người demo. Không phải đăng nhập hay phân quyền nhân viên.")
    st.radio("Nguồn chat và ghi âm", ["api", "preview"],
             format_func=lambda mode: "Kết nối API" if mode == "api" else "Chỉ xem giao diện",
             index=0 if st.session_state["ui_source"] == "api" else 1,
             key="_presenter_source", on_change=_store_source)
    if st.session_state["ui_source"] == "preview":
        st.selectbox("Tình huống màn khách", list(CASES),
                     index=list(CASES).index(st.session_state.get("preview_case", "returning")),
                     format_func=lambda key: CASES[key]["label"], key="_preview_case",
                     on_change=lambda: st.session_state.update(preview_case=st.session_state["_preview_case"]))
        st.caption("Chỉ xem dữ liệu mẫu; không tạo phản hồi AI, không gọi API.")
        return
    sessions = conversations()
    current = st.session_state["customer_selected_session"]
    selected = st.selectbox("Hội thoại đang trình bày", list(sessions),
                            index=list(sessions).index(current), format_func=lambda key: sessions[key].label,
                            key=f"_presenter_session_{len(sessions)}_{current}")
    if selected != current:
        st.session_state["customer_selected_session"] = selected
        st.rerun()
    with st.expander("Tạo cuộc hội thoại mới", expanded=not any(item.messages for item in sessions.values())):
        st.caption("Tạo phiên mới, không đóng/chốt memory của phiên cũ. Định danh chỉ gửi bootstrap, không lặp ở các lượt đã chốt.")
        with st.form("presenter_new_session", clear_on_submit=True):
            channel = st.selectbox("Kênh", list(CHANNELS), format_func=CHANNELS.get)
            business_day = st.date_input("Ngày nghiệp vụ", value=date.today())
            identity_kind = st.selectbox("Loại định danh", list(IDENTIFIERS))
            identity_value = st.text_input("Định danh (tùy chọn)", type="password",
                                          help="Chỉ dùng dữ liệu được phép. Không dùng thông tin cá nhân làm mã phiên.")
            submitted = st.form_submit_button("Tạo hội thoại", type="primary", width="stretch")
        if submitted:
            identifiers = {}
            if IDENTIFIERS[identity_kind] and identity_value.strip():
                identifiers[IDENTIFIERS[identity_kind]] = identity_value.strip()
            conversation = create_conversation(channel, business_day.isoformat(), identifiers)
            conversation.label = f"Hội thoại {len(sessions) + 1:02d} · {CHANNELS[channel]}"
            sessions[conversation.id] = conversation
            st.session_state["customer_selected_session"] = conversation.id
            st.rerun()
    conversation = sessions[current]
    with st.expander("Kênh và ngày cho lượt tiếp theo"):
        with st.form(f"presenter_metadata_{current}"):
            channels = list(CHANNELS)
            channel = st.selectbox("Kênh gửi", channels, index=channels.index(conversation.channel), format_func=CHANNELS.get)
            business_day = st.date_input("Ngày liên hệ", value=date.fromisoformat(conversation.call_date))
            apply = st.form_submit_button("Áp dụng cho lượt mới", disabled=conversation.pending is not None)
        if apply:
            conversation.channel = channel
            conversation.call_date = business_day.isoformat()
            st.rerun()
        st.caption("Lượt đang chờ giữ nguyên payload để retry. Đổi người khách: tạo hội thoại mới.")
    st.caption("State giao diện chỉ trong phiên trình duyệt này. Tab mới không tự đồng bộ; chưa có API danh sách hội thoại hoặc nhắn tin nhân viên.")


def render_evidence() -> None:
    st.markdown("### Kết quả demo")
    st.caption("Chưa kết nối báo cáo đánh giá")
    st.write("Không có số liệu được nạp trên giao diện này. Chạy script đánh giá của dự án để có baseline, kết quả hệ thống và vòng cải tiến.")
    st.button("Nạp báo cáo", disabled=True, help="Chưa có hợp đồng dữ liệu/API báo cáo để hiển thị an toàn.", width="stretch")
