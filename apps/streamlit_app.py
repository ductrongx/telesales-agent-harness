"""HTTP-only product UI. Run: uv run streamlit run apps/streamlit_app.py."""
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
import streamlit as st

from contact_center import audio, customer, presenter, telesale
from contact_center.client import ApiClient
from contact_center.theme import apply_theme

st.set_page_config(page_title="SudoCode · Contact Center", page_icon=":material/support_agent:", layout="wide", initial_sidebar_state="collapsed")
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
apply_theme()
if "ui_source" not in st.session_state:
    st.session_state["ui_source"] = "preview" if os.environ.get("UI_MODE", "api").lower() == "preview" else "api"

base_url = os.environ.get("UI_API_BASE_URL", "http://127.0.0.1:8000").strip()
config_valid = True
try:
    timeout = float(os.environ.get("UI_API_TIMEOUT", "150"))
    parsed = urlsplit(base_url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError("Invalid UI configuration")
    client = ApiClient(base_url, timeout)
except (ValueError, TypeError):
    config_valid = False
    client = None


def render_connected(view) -> None:
    if not config_valid and st.session_state["ui_source"] == "api":
        st.error("Cấu hình kết nối không hợp lệ. Kiểm tra UI_API_BASE_URL và UI_API_TIMEOUT trong .env.")
        st.caption("Không gửi yêu cầu và không tự chuyển sang dữ liệu minh hoạ.")
        return
    view(client, st.session_state["ui_source"] == "api" and config_valid)

def render_customer() -> None:
    with st.container(horizontal=True, vertical_alignment="center", key="demo-role-switch"):
        label = "ĐANG XEM VAI KHÁCH HÀNG · DEMO" if st.session_state["ui_source"] == "preview" else "MÀN KHÁCH HÀNG"
        st.markdown(f'<span class="cc-demo-role">{label}</span>', unsafe_allow_html=True)
        st.page_link(pages[1], label="Mở Workspace Telesale", icon=":material/support_agent:")
    render_connected(customer.render)


pages = [
    st.Page(render_customer, title="Khách hàng", icon=":material/chat_bubble_outline:", url_path="hoi-thoai", default=True),
    st.Page(lambda: telesale.render(st.session_state["ui_source"] == "preview"), title="Telesale", icon=":material/support_agent:", url_path="telesale"),
    st.Page(lambda: render_connected(audio.render), title="Ghi âm", icon=":material/graphic_eq:", url_path="ghi-am"),
]
navigation = st.navigation(pages, position="hidden")
if navigation.title != "Khách hàng":
    with st.container(horizontal=True, vertical_alignment="center", key="product-header"):
        st.markdown('<div class="cc-brand"><span class="cc-logo">S</span><span>SudoCode'
                    '<span class="cc-brand-caption">CONTACT CENTER</span></span></div>', unsafe_allow_html=True)
        st.page_link(pages[1], label="Telesale", icon=":material/support_agent:")
        st.page_link(pages[2], label="Ghi âm", icon=":material/graphic_eq:")
        with st.popover("Kết quả demo", icon=":material/assessment:"):
            presenter.render_evidence()
        with st.popover("Trình diễn", icon=":material/tune:"):
            presenter.render_controls()
            st.page_link(pages[0], label="Mở màn khách hàng", icon=":material/open_in_new:")
    st.markdown('<div class="cc-internal-caption">KHÔNG GIAN NỘI BỘ <span>Demo theo vai · chưa có phân quyền production</span></div>', unsafe_allow_html=True)
else:
    st.markdown('<style>.block-container {max-width: 900px !important;}</style>', unsafe_allow_html=True)
navigation.run()
