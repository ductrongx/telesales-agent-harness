"""Small shared view helpers; text is projected and HTML is escaped."""
from html import escape

import streamlit as st

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


def safe_display(text: str) -> str:
    return PIIVault().redact(str(text))


def page_header(title: str, subtitle: str, source: str = "API") -> None:
    st.markdown(
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap;margin:.5rem 0">'
        f'<h1>{escape(title)}</h1><span class="source-badge">{escape(source)}</span></div>',
        unsafe_allow_html=True,
    )
    st.caption(subtitle)


def empty_state(title: str, description: str) -> None:
    st.markdown(
        '<div class="empty-state"><div class="empty-mark" aria-hidden="true">SC</div>'
        f'<h3>{escape(title)}</h3><p>{escape(description)}</p></div>',
        unsafe_allow_html=True,
    )
