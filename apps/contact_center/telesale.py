"""Employee workspace with full UI-only handoff behavior until backend contracts exist."""
from html import escape

import streamlit as st

from .components import page_header, safe_display
from .fixtures import CASES
from .mock_state import accept_staff, complete, display_messages, ensure_case, send_customer, send_staff


STATUS_LABELS = {
    "idle": "Chưa yêu cầu",
    "queued": "Chờ tiếp nhận",
    "accepted": "Nhân viên đang xử lý",
    "completed": "Đã hoàn tất",
}


def _memory(case: dict) -> None:
    st.markdown('<div class="cc-section-label">BỘ NHỚ KHÁCH HÀNG</div>', unsafe_allow_html=True)
    profile, history, pending = st.tabs(["Hồ sơ", "Lịch sử", "Việc cần làm"])
    with profile:
        for label, value in case["profile"].items():
            st.caption(label)
            st.text(safe_display(value))
        with st.expander("Nguồn thông tin"):
            st.caption("Fixture minh hoạ cho UI; chưa đọc từ CRM hoặc memory backend.")
    with history:
        for episode in case["episodes"]:
            st.markdown('<div class="cc-timeline">' + escape(safe_display(episode)) + '</div>', unsafe_allow_html=True)
        st.markdown("**Giá đã báo · lịch sử**")
        for price in case["prices"]:
            st.caption(safe_display(price))
    with pending:
        st.markdown(safe_display(case["handoff"]))
        st.caption("Việc mẫu chỉ cập nhật trong mock state của trình duyệt.")


def _mock_conversation(case_key: str, case: dict, status: str, interactive: bool) -> None:
    st.markdown('<div class="cc-section-label">HỘI THOẠI</div>', unsafe_allow_html=True)
    messages = case["conversation"] + display_messages(case_key)
    for message in messages:
        role = "user" if message["role"] == "Khách hàng" else "assistant"
        with st.chat_message(role, avatar=":material/person:" if role == "user" else ":material/support_agent:"):
            st.caption(message["role"])
            st.text(safe_display(message["text"]))
    if status == "accepted" and interactive:
        with st.form(f"staff_message_{case_key}", clear_on_submit=True):
            text = st.text_input("Tin nhắn nhân viên", placeholder="Nhập lời phản hồi cho khách…")
            sent = st.form_submit_button("Gửi tin nhắn", type="primary", width="stretch")
        if sent and text.strip():
            send_staff(case_key, text)
            st.rerun()
        with st.expander("Mô phỏng khách gửi tiếp"):
            with st.form(f"customer_message_{case_key}", clear_on_submit=True):
                customer_text = st.text_input("Tin nhắn khách hàng", placeholder="Ví dụ: Tôi muốn xác nhận lại ưu đãi…")
                customer_sent = st.form_submit_button("Thêm tin khách")
            if customer_sent and customer_text.strip():
                send_customer(case_key, customer_text)
                st.rerun()
    elif status == "queued":
        st.info("Khách đang chờ nhân viên nhận xử lý. Sau khi nhận, ô chat hai chiều sẽ mở.")
    elif status == "completed":
        st.success("Phiên đã hoàn tất trong mock state. Không tự bật lại AI.")
    else:
        st.caption("Nhấn Gặp nhân viên ở màn khách preview để đưa case vào hàng chờ.")


def _handoff_actions(case_key: str, status: str, interactive: bool) -> None:
    with st.expander("Handoff Brief · bàn giao công việc", expanded=status == "queued"):
        st.markdown(safe_display(CASES[case_key]["handoff"]))
        if status == "queued":
            if st.button("Nhận xử lý", type="primary", width="stretch", disabled=not interactive, key=f"accept_{case_key}"):
                accept_staff(case_key)
                st.rerun()
        elif status == "accepted":
            st.caption("Chuyển sang Preview để mô phỏng nhận xử lý." if not interactive else "Bạn đang là người phụ trách mock. AI mock không tự trả lời sau khi nhận.")
        elif status == "completed":
            st.caption("Đã chốt mock; trạng thái không tự chuyển lại cho AI.")
        else:
            st.caption("Chưa có yêu cầu bàn giao trong case này.")


def _complete_actions(case_key: str, status: str, interactive: bool) -> None:
    with st.expander("Kết thúc phiên & phản hồi", expanded=status == "accepted"):
        outcome = st.selectbox("Kết quả", ["Hẹn lại", "Chưa quyết định", "Chốt đơn", "Chuyển hỗ trợ"],
                               disabled=not interactive or status != "accepted", key=f"outcome_{case_key}")
        feedback = st.text_area("Feedback nhân viên", disabled=not interactive or status != "accepted",
                                placeholder="Điều gì cần cải thiện trong lượt này?", key=f"feedback_{case_key}")
        if st.button("Hoàn tất phiên", disabled=not interactive or status != "accepted", width="stretch", key=f"complete_{case_key}"):
            complete(case_key, outcome, feedback)
            st.rerun()
        if status == "completed":
            state = ensure_case(case_key)
            st.caption(f'Outcome mock: {state["outcome"] or "Chưa ghi"} · Feedback: {state["feedback"] or "Không có"}')


def render(interactive: bool = True) -> None:
    source = "MOCK UI · TƯƠNG TÁC" if interactive else "MOCK UI · API CHƯA CÓ ENDPOINT"
    page_header("Workspace nhân viên", "Hàng chờ, Call Brief và chat hai chiều mô phỏng cho telesale.", source)
    st.caption("Luồng đầy đủ chỉ chạy ở Preview: yêu cầu → chờ → nhận → chat → hoàn tất. API mode chỉ xem khung, không tạo state backend.")
    selected = st.session_state.get("telesale_fixture_case", "returning")
    if selected not in CASES:
        selected = "returning"
    case = CASES[selected]
    state = ensure_case(selected)
    status = state["status"]
    with st.container(key="workspace-regions"):
        left, center, right = st.columns([.95, 2.3, 1.2], gap="medium")
        with left:
            with st.container(border=True, key="workspace-list"):
                st.markdown('<div class="cc-section-label">HÀNG CHỜ TƯ VẤN</div>', unsafe_allow_html=True)
                st.caption("Mock state · chọn case để mô phỏng nhân viên")
                for key, item in CASES.items():
                    item_state = ensure_case(key)
                    label = f'{item["profile"]["Khách mẫu"]} · {STATUS_LABELS[item_state["status"]]}'
                    if st.button(label, key=f"telesale-select-{key}", width="stretch",
                                 type="primary" if key == selected else "secondary"):
                        st.session_state["telesale_fixture_case"] = key
                        st.rerun()
                    st.caption(f'{item["channel"]} · {item["label"]}')
                st.divider()
                st.caption("Mock state chỉ tồn tại trong phiên trình duyệt; sau này thay bằng API inbox/handoff.")
        with center:
            with st.container(border=True, key="workspace-conversation"):
                st.subheader(case["profile"]["Khách mẫu"])
                st.caption(f'{case["channel"]} · {STATUS_LABELS[status]} · {"Tư vấn viên demo" if state["owner"] else "Chưa có người nhận"}')
                with st.container(key="call-brief"):
                    st.markdown('<div class="cc-panel-title">Call Brief <span class="cc-hint">/ trước khi tư vấn</span></div>', unsafe_allow_html=True)
                    st.markdown(safe_display(case["brief"]))
                if selected == "returning":
                    st.caption("Giá cũ ≠ giá hiện hành. Cần kiểm lại giá, ưu đãi và tồn kho trước khi xác nhận mua.")
                _mock_conversation(selected, case, status, interactive)
                _handoff_actions(selected, status, interactive)
                _complete_actions(selected, status, interactive)
        with right:
            with st.container(border=True, key="workspace-memory"):
                _memory(case)
