"""Telesales workspace and separate customer simulator; HTTP clients only."""
import os
from pathlib import Path

from dotenv import load_dotenv
import streamlit as st

from contact_center import audio, customer, presenter, telesale
from contact_center.client import ApiClient
from contact_center.theme import apply_theme
from ecommerce_callcenter_agent.guardrails.pii import safe_source_id


st.set_page_config(page_title="SudoCode · AI Telesale", page_icon=":material/support_agent:",
                   layout="wide", initial_sidebar_state="collapsed")
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
apply_theme()
try:
    client = ApiClient(os.environ.get("UI_API_BASE_URL", "http://127.0.0.1:8000").strip(),
                       float(os.environ.get("UI_API_TIMEOUT", "150")))
    configured = True
except (ValueError, TypeError):
    client, configured = None, False

st.session_state.setdefault("staff_id", "sale-01")


def update_operator():
    value = st.session_state.get("operator_id_input", "").strip()
    try:
        safe_source_id(value)
        if not value or any(char.isspace() for char in value) or len(value) > 128:
            raise ValueError
    except ValueError:
        st.session_state["operator_error"] = "Dùng mã nhân viên ngắn, không có khoảng trắng hoặc thông tin cá nhân."
    else:
        st.session_state["staff_id"] = value
        st.session_state.pop("operator_error", None)


pages = [
    st.Page(lambda: telesale.render(client, configured), title="Hội thoại",
            icon=":material/forum:", default=True),
    st.Page(lambda: presenter.render(client, configured), title="Hiệu quả & demo",
            icon=":material/monitoring:", url_path="hieu-qua"),
    st.Page(lambda: customer.render(client, configured), title="Mô phỏng khách hàng",
            icon=":material/chat_bubble_outline:", url_path="khach-hang"),
    st.Page(lambda: audio.render(client, configured), title="Ghi âm offline",
            icon=":material/graphic_eq:", url_path="ghi-am"),
]
navigation = st.navigation(pages, position="hidden")
if navigation.title != "Mô phỏng khách hàng":
    with st.container(horizontal=True, vertical_alignment="center", key="product-header"):
        st.markdown('<div class="cc-brand"><span class="cc-logo" aria-hidden="true">S</span>'
                    '<span>SudoCode<span class="cc-brand-caption">AI TELESALE WORKSPACE</span></span></div>',
                    unsafe_allow_html=True)
        st.page_link(pages[0], label="Hội thoại", icon=":material/forum:")
        st.page_link(pages[1], label="Hiệu quả & demo", icon=":material/monitoring:")
        with st.popover(st.session_state["staff_id"], icon=":material/badge:"):
            st.text_input("Mã nhân viên", value=st.session_state["staff_id"],
                          key="operator_id_input", on_change=update_operator)
            if st.session_state.get("operator_error"):
                st.error(st.session_state["operator_error"])
            st.caption("Mã ghi nhận người nhận/gửi tin, không phải đăng nhập. Hệ thống chưa có auth.")
            st.page_link(pages[3], label="Ghi âm offline", icon=":material/graphic_eq:")
    st.markdown('<div class="cc-shell-note">Không gian nội bộ · Theo dõi AI, tiếp nhận đúng ngữ cảnh, hỗ trợ khách xuyên suốt.</div>', unsafe_allow_html=True)
else:
    st.markdown('<style>.block-container {max-width:880px!important;padding-top:1.4rem;}</style>', unsafe_allow_html=True)
if not configured:
    st.error("Cấu hình UI_API_BASE_URL hoặc UI_API_TIMEOUT không hợp lệ. Không tự chuyển sang dữ liệu minh họa.")
navigation.run()
