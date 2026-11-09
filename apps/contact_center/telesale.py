"""Operational inbox: passive AI monitoring, explicit acceptance and staff messaging."""
from datetime import datetime
from html import escape
from uuid import UUID

import streamlit as st

from .components import (channel_label, chat_bubble, conversation_label, empty_state,
                         page_header, render_brief, safe_display, status_badge)
from .state import new_message, receipt_final, refresh_messages

FILTERS = {"Tất cả": (None, None), "AI đang tư vấn": ("agent", "active"),
           "Chờ tiếp nhận": ("queue", "active"), "Của tôi": ("staff", "active"),
           "Đã kết thúc": (None, "closed")}
FACTS = {"room_area_m2": "Diện tích phòng", "budget_vnd": "Ngân sách", "has_kids": "Gia đình có trẻ nhỏ",
         "noise_sensitivity": "Ưu tiên độ ồn", "product_advised": "Sản phẩm quan tâm",
         "honorific": "Cách xưng hô", "preferred_contact_time": "Giờ liên hệ phù hợp"}


def _time(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%H:%M · %d/%m")
    except (ValueError, TypeError):
        return ""


def _selected():
    value = st.session_state.get("telesale_conversation") or st.query_params.get("conversation")
    try:
        return str(UUID(str(value))) if value else None
    except (ValueError, TypeError, AttributeError):
        return None


def _reset_filter():
    st.session_state["telesale_pages"] = 1
    st.session_state.pop("telesale_list_cache", None)


def _list(client, staff_id):
    label = st.session_state.get("telesale_filter", "Tất cả")
    owner, status = FILTERS[label]
    rows, before, success = [], None, True
    for _ in range(st.session_state.get("telesale_pages", 1)):
        result = client.list_conversations(owner_type=owner, status=status,
            staff_id=staff_id if label == "Của tôi" else None, before_id=before, limit=50)
        if not result.ok:
            success = False
            st.warning(result.error_message or "Chưa tải được danh sách phiên.")
            break
        page = result.data["conversations"]
        rows.extend(page)
        st.session_state["telesale_has_more"] = len(page) == 50
        if len(page) < 50:
            break
        before = page[-1]["id"]
    cache_key = (label, staff_id)
    if success:
        st.session_state["telesale_list_cache"] = (cache_key, rows)
    else:
        cached = st.session_state.get("telesale_list_cache")
        if cached and cached[0] == cache_key:
            rows = cached[1]
            st.caption("Danh sách đã tải trước đó; trạng thái có thể đã cũ.")
    query = st.session_state.get("telesale_search", "").strip().casefold()
    if query:
        rows = [row for row in rows if query in conversation_label(row).casefold()
                or query in str((row.get("last_message") or {}).get("content", "")).casefold()]
    return rows


def _inbox(rows):
    st.markdown('<div class="cc-section-label">DANH SÁCH HỘI THOẠI</div>', unsafe_allow_html=True)
    st.caption(f"{len(rows)} phiên trong danh sách đã tải · tự cập nhật 3 giây")
    if not rows:
        empty_state("Chưa có phiên phù hợp", "Mở trang khách để bắt đầu một cuộc tư vấn thật.")
        st.link_button("Mở trang khách", "/khach-hang", icon=":material/open_in_new:", width="stretch")
    with st.container(height=530, border=False):
        for row in rows:
            selected = row["id"] == _selected()
            if st.button(conversation_label(row), key=f"select-{row['id']}", width="stretch",
                         type="primary" if selected else "secondary"):
                st.session_state["telesale_conversation"] = row["id"]
                st.query_params["conversation"] = row["id"]
            st.markdown(status_badge(row), unsafe_allow_html=True)
            st.caption(f"{channel_label(row['channel'])} · {_time(row.get('updated_at'))}")
            message = row.get("last_message")
            if message:
                content = message.get("content", "")
                rendered = (str(content) if message.get("sender_type") == "agent"
                            else safe_display(content))
                st.markdown(f'<div class="cc-list-preview">{escape(rendered)}</div>', unsafe_allow_html=True)
            st.divider()
    if st.session_state.get("telesale_has_more"):
        if st.button("Tải thêm hội thoại", key="workspace-more", width="stretch"):
            st.session_state["telesale_pages"] = st.session_state.get("telesale_pages", 1) + 1
            st.rerun(scope="fragment")


def _staff_send(client, conversation_id, staff_id, payload):
    result = client.send_staff(conversation_id, staff_id, payload)
    st.session_state[f"staff-error-{conversation_id}"] = result.error_message
    if receipt_final(result):
        st.session_state.pop(f"staff-pending-{conversation_id}", None)
        if result.ok:
            st.session_state[f"staff-revision-{conversation_id}"] = st.session_state.get(f"staff-revision-{conversation_id}", 0) + 1


def _conversation(client, staff_id, current, case):
    cid = current["id"]
    closed = current["status"] == "closed"
    st.markdown(f"### {conversation_label(current)}")
    st.markdown(status_badge(current), unsafe_allow_html=True)
    assigned = current.get("assigned_staff_id")
    st.caption(f"{channel_label(current['channel'])} · {_time(current.get('created_at'))}"
               + (f" · Phụ trách: {safe_display(assigned)}" if assigned else " · Chưa có nhân viên nhận"))
    key = f"staff-history-{cid}"
    messages, error = refresh_messages(client, cid, st.session_state.get(key, []))
    st.session_state[key] = messages
    if error:
        st.warning(error)
    visible = st.session_state.get(f"staff-visible-{cid}", 80)
    if len(messages) > visible and st.button("Xem lịch sử trước đó", key=f"staff-older-{cid}"):
        st.session_state[f"staff-visible-{cid}"] = visible + 80
        st.rerun(scope="fragment")
    with st.container(height=430, border=False, autoscroll=True):
        if not messages:
            empty_state("Phiên vừa được mở", "Tin khách và phản hồi AI sẽ xuất hiện ở đây. Mở xem không làm gián đoạn agent.")
        for message in messages[-visible:]:
            chat_bubble(message)
    waiting = case and case.get("status") in {"queued", "unknown"} and not closed
    if waiting:
        if case["status"] == "unknown":
            st.warning("Kết quả ticket bên ngoài chưa chắc chắn. Nhận phiên chỉ chuyển quyền hỗ trợ trong hệ thống này.")
        else:
            st.info("Khách đang chờ. Đọc brief bên cạnh rồi nhận phiên để tiếp tục trò chuyện.")
        if st.button("Nhận phiên", icon=":material/person_add:", type="primary", width="stretch", key=f"accept-{case['id']}"):
            result = client.accept_handoff(case["id"], staff_id)
            if result.ok:
                st.rerun(scope="fragment")
            st.error(result.error_message or "Chưa nhận được phiên.")
    can_send = not closed and current["owner_type"] == "staff" and assigned == staff_id
    if can_send:
        pending = st.session_state.get(f"staff-pending-{cid}")
        error = st.session_state.get(f"staff-error-{cid}")
        if error:
            st.error(error)
        if pending:
            st.warning("Tin đang chờ xác nhận. Không tạo mã gửi mới khi kiểm tra lại.")
            if st.button("Kiểm tra lại tin đã gửi", key=f"staff-retry-{cid}"):
                _staff_send(client, cid, staff_id, pending)
                st.rerun(scope="fragment")
        revision = st.session_state.get(f"staff-revision-{cid}", 0)
        with st.form(f"staff-compose-{cid}-{revision}", clear_on_submit=False):
            text = st.text_area("Soạn tin nhắn cho khách", key=f"staff-draft-{cid}-{revision}",
                                max_chars=16000, height=90, disabled=bool(pending), placeholder="Tiếp nối câu chuyện từ brief và lịch sử…")
            sent = st.form_submit_button("Gửi tin nhắn", type="primary", icon=":material/send:", disabled=bool(pending), width="stretch")
        if sent and text.strip():
            payload = new_message(text)
            st.session_state[f"staff-pending-{cid}"] = payload
            _staff_send(client, cid, staff_id, payload)
            st.rerun(scope="fragment")
        with st.expander("Kết thúc phiên"):
            confirm = st.checkbox("Tôi xác nhận kết thúc cuộc trò chuyện", key=f"close-confirm-{cid}")
            if st.button("Kết thúc phiên", key=f"close-{cid}", disabled=not confirm or bool(pending)):
                result = client.close_conversation(cid)
                if result.ok:
                    st.rerun(scope="fragment")
                st.error(result.error_message or "Chưa đóng được phiên.")
    elif closed:
        st.caption("Phiên đã kết thúc. Lịch sử vẫn được lưu, không tự bật lại AI.")
    elif current["owner_type"] == "agent":
        st.caption("Đang quan sát AI tư vấn. Xem phiên không đồng nghĩa nhận quyền trả lời.")
    elif current["owner_type"] == "staff":
        st.caption("Phiên do nhân viên khác phụ trách; bạn đang xem lịch sử.")
    with st.expander("Thông tin phiên"):
        st.caption("Conversation ID cũng là session ID. Không dùng mã này làm định danh khách.")
        st.code(cid, language=None)
        st.link_button("Mở phiên ở trang khách", f"/khach-hang?conversation={cid}", icon=":material/open_in_new:")


def _context(context, current):
    st.markdown('<div class="cc-section-label">NGỮ CẢNH TIẾP NỐI</div>', unsafe_allow_html=True)
    phase = {"agent": 0, "queue": 1, "staff": 2}[current["owner_type"]]
    st.markdown('<div class="cc-journey">' + ''.join(
        f'<span class="cc-step {"cc-step-active" if index == phase else "cc-step-done" if index < phase else ""}">{label}</span>'
        for index, label in enumerate(("AI tư vấn", "Chờ nhận", "Nhân viên"))) + '</div>', unsafe_allow_html=True)
    brief_tab, profile_tab, history_tab = st.tabs(["Bàn giao", "Hồ sơ", "Lịch sử"])
    case = context.get("handoff")
    with brief_tab:
        render_brief(case.get("brief_snapshot") if case else None)
        if case:
            st.caption(f"Ticket: {safe_display(case.get('external_ticket_id') or 'chưa xác nhận')} · {safe_display(case['status'])}")
    memory = context.get("memory") or {}
    data = memory.get("data") if memory.get("status") == "available" else None
    if not isinstance(data, dict):
        note = {"disabled": "Memory chưa được bật cho backend này.",
                "identity_unresolved": "Chưa xác định được khách. Không mở hồ sơ để đoán danh tính.",
                "error": "Chưa tải được bộ nhớ khách; không coi là khách chưa có lịch sử."}.get(memory.get("status"), "Chưa có dữ liệu bộ nhớ.")
        for tab in (profile_tab, history_tab):
            with tab:
                st.info(note)
        return
    profile = data.get("profile") or {}
    with profile_tab:
        facts = profile.get("data") or {}
        if not facts:
            st.caption("Chưa có thông tin hồ sơ được lưu cho khách này.")
        for name, fact in facts.items():
            value = fact.get("value")
            if name.endswith("_vnd") and isinstance(value, (int, float)):
                value = f"{value:,.0f} ₫".replace(",", ".")
            elif isinstance(value, bool):
                value = "Có" if value else "Không"
            elif name == "room_area_m2":
                value = f"{value} m²"
            st.markdown(f"**{safe_display(FACTS.get(name, name.replace('_', ' ')))}**")
            st.text(safe_display(value))
            label = {"usable": "Còn hiệu lực", "stale": "Cần xác nhận lại", "disputed": "Khách đã phủ nhận"}.get(fact.get("status"), "Chưa rõ hiệu lực")
            st.caption(label + (" · Đã xác nhận" if fact.get("confirmation") == "confirmed" else " · Thông tin đã ghi nhận"))
            if fact.get("source"):
                with st.expander("Xem nguồn"):
                    st.text(safe_display(fact["source"]))
        for warning in profile.get("stale_warnings", []):
            st.warning(safe_display(warning))
    with history_tab:
        episodes = (data.get("episodic") or {}).get("items", [])
        if not episodes:
            st.caption("Chưa có tóm tắt phiên trước trong bộ nhớ.")
        for episode in episodes:
            with st.container(border=True):
                st.caption(f"{episode.get('date', '')} · {channel_label(episode.get('channel'))}")
                st.text(safe_display(episode.get("summary") or "Chưa có tóm tắt hoàn thành."))
        commerce = data.get("commerce") or {}
        if commerce.get("quotes_history"):
            st.markdown("**Giá đã báo · không phải giá hiện hành**")
        for quote in commerce.get("quotes_history", []):
            amount = quote.get("price_quoted_vnd")
            price = f"{amount:,.0f} ₫".replace(",", ".") if isinstance(amount, (int, float)) else "Chưa rõ giá"
            st.caption(f"{safe_display(quote.get('sku', ''))} · {price} · {safe_display(quote.get('quoted_on', ''))}")
        for journey in commerce.get("journeys", []):
            if journey.get("pending_action"):
                st.markdown("**Việc cần tiếp nối**")
                st.text(safe_display(journey["pending_action"]))


@st.fragment(run_every="3s")
def _workspace(client, staff_id):
    rows = _list(client, staff_id)
    with st.container(key="workspace-regions"):
        left, center, right = st.columns([.95, 2.1, 1.1], gap="medium")
        with left:
            with st.container(border=True, key="workspace-list"):
                _inbox(rows)
        cid = _selected()
        current, context = None, None
        if cid:
            fetched = client.get_conversation(cid)
            if fetched.ok:
                current = fetched.data
                result = client.staff_context(cid)
                if result.ok:
                    context = result.data
                    current = context["conversation"]
                else:
                    st.warning(result.error_message or "Chưa tải được ngữ cảnh của phiên.")
            else:
                st.warning(fetched.error_message or "Chưa tải được phiên đã chọn.")
        with center:
            with st.container(border=True, key="workspace-conversation"):
                if current:
                    _conversation(client, staff_id, current, context.get("handoff") if context else None)
                else:
                    empty_state("Tiếp nhận đúng ngữ cảnh", "Chọn một hội thoại để xem AI đang tư vấn, hoặc mở hàng chờ để nhận phiên cần nhân viên.")
        with right:
            with st.container(border=True, key="workspace-memory"):
                if context:
                    _context(context, current)
                else:
                    empty_state("Một góc nhìn xuyên phiên", "Brief, hồ sơ và lịch sử được tải theo đúng khách đang chọn, không theo dữ liệu minh họa.")


def render(client, enabled=True):
    page_header("Trung tâm hội thoại", "AI xử lý những câu hỏi thường gặp. Bạn tiếp nhận những cuộc trò chuyện cần con người.")
    if not enabled:
        empty_state("Chưa có kết nối backend", "Kiểm tra cấu hình API. Workspace không chuyển sang dữ liệu minh họa khi lỗi.")
        return
    st.session_state.setdefault("telesale_pages", 1)
    st.radio("Lọc hội thoại", list(FILTERS), horizontal=True, key="telesale_filter",
             on_change=_reset_filter, label_visibility="collapsed")
    st.text_input("Tìm trong danh sách đã tải", placeholder="Tìm theo khách hoặc nội dung tin gần nhất…", key="telesale_search")
    _workspace(client, st.session_state.get("staff_id", "sale-01"))
