"""Product shell styling; native widgets keep labels, keyboard and focus behavior."""
import streamlit as st


def apply_theme() -> None:
    st.markdown('''<style>
    :root {
        --cc-accent: #2563eb; --cc-fg: #172b4d; --cc-muted: #52627a;
        --cc-surface: #ffffff; --cc-border: #dce3ed; --cc-soft: #eff4fc;
    }
    .stApp {background: #f4f6fa; color: var(--cc-fg);}
    .block-container {max-width: 1510px; padding: 1.4rem 2.2rem 2rem;}
    [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"],
    [data-testid="stSidebarCollapsedControl"], #MainMenu, footer {display: none !important;}
    h1 {font-size: 1.8rem !important; letter-spacing: -.04rem; font-weight: 700 !important; padding: 0 !important;}
    h2 {font-size: 1.2rem !important; letter-spacing: -.02rem;}
    h3 {font-size: 1.05rem !important;}
    p, label {line-height: 1.6;}
    [data-testid="stCaptionContainer"] {color: var(--cc-muted); font-size: .84rem;}
    .cc-brand, .cc-customer-brand {display: flex; gap: .75rem; align-items: center; font-size: 1.16rem; font-weight: 750; letter-spacing: -.035rem;}
    .cc-logo {display: grid; place-items: center; flex: 0 0 38px; height: 38px; background: var(--cc-accent); color: white; border-radius: 11px; font-weight: 800; font-size: 1.3rem;}
    .cc-brand-caption {display: block; color: var(--cc-muted); font-size: .7rem; font-weight: 500; letter-spacing: .06rem; margin-top: .1rem;}
    .st-key-product-header {padding: .25rem 0 1rem; border-bottom: 1px solid var(--cc-border); gap: .65rem !important;}
    .st-key-product-header [data-testid="stPageLink"] a {min-height: 44px; border-radius: 8px; padding: .6rem .85rem; white-space: nowrap; font-weight: 600;}
    .st-key-product-header [data-testid="stPageLink"] a[aria-current="page"] {background: #e7efff; color: #1d4ed8;}
    .cc-internal-caption {font-size: .7rem; color: var(--cc-muted); font-weight: 700; letter-spacing: .09rem; margin: .7rem 0 .2rem;}
    .cc-internal-caption span {font-size: .76rem; letter-spacing: 0; font-weight: 400; margin-left: .8rem;}
    .source-badge {display: inline-flex; align-items: center; width: fit-content; border: 1px solid var(--cc-border); border-radius: 6px; padding: .3rem .6rem; font-size: .7rem; font-weight: 700; letter-spacing: .035rem; background: var(--cc-surface); color: var(--cc-muted); line-height: 1.5;}
    .cc-section-label {font-size: .72rem; letter-spacing: .08rem; font-weight: 700; color: var(--cc-muted); margin: .3rem 0 .8rem;}
    .cc-panel-title {font-size: .95rem; font-weight: 700; margin: .5rem 0 .7rem;}
    .cc-hint {font-size: .84rem; color: var(--cc-muted);}
    .cc-brief {background: var(--cc-soft); border: 1px solid #d6e3fc; border-radius: 10px; padding: 1rem 1.1rem;}
    .cc-timeline {border-left: 2px solid #cddcf4; padding: .2rem 0 .8rem 1rem; margin-left: .4rem;}
    [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlockBorderWrapper"] {border-color: var(--cc-border);}
    .st-key-demo-role-switch {justify-content: flex-end; gap: .7rem !important; margin: .2rem 0 1rem;}
    .cc-demo-role {font-size: .7rem; letter-spacing: .08rem; font-weight: 700; color: var(--cc-muted);}
    .cc-session-setup-title {font-size: .92rem; font-weight: 700; margin: .35rem 0 .15rem;}
    .st-key-customer-surface {background: white; padding: .45rem; border-radius: 14px !important; box-shadow: 0 6px 24px #172b4d06;}
    .st-key-workspace-list button {text-align: left;}
    .st-key-call-brief {background: var(--cc-soft); border: 1px solid #d6e3fc; border-radius: 10px; padding: .85rem 1rem;}
    .st-key-call-brief p {font-size: .9rem;}
    .st-key-workspace-list button p {text-align: left; white-space: normal;}
    .st-key-workspace-memory [data-testid="stTabs"] {min-width: 0;}
    .cc-message {display: flex; align-items: flex-start; gap: .65rem; margin: .9rem 0; max-width: 92%;}
    .cc-avatar {flex: 0 0 30px; height: 30px; display: grid; place-items: center; font-size: .65rem; font-weight: 750; background: #e8eef8; color: #334f7a; border-radius: 9px;}
    .cc-message-body {min-width: 0;}
    .cc-message-author {font-size: .74rem; color: var(--cc-muted); margin-bottom: .3rem;}
    .cc-message-text {font-size: .94rem; line-height: 1.65; padding: .8rem 1rem; background: #edf2f8; border-radius: 0 12px 12px 12px; white-space: pre-wrap; overflow-wrap: anywhere;}
    .cc-message-customer {margin-left: auto; flex-direction: row-reverse;}
    .cc-message-customer .cc-message-author {text-align: right;}
    .cc-message-customer .cc-message-text {background: #2563eb; color: white; border-radius: 12px 0 12px 12px;}
    .cc-message-customer .cc-avatar {background: #e8efff; color: #1d4ed8;}
    .cc-customer-brand {margin: .25rem 0 .65rem;}
    .cc-customer-brand .cc-brand-caption {letter-spacing: 0; font-size: .78rem;}
    .st-key-customer-surface {background: white; padding: .45rem; border-radius: 14px !important; box-shadow: 0 6px 24px #172b4d06;}
    .cc-chat-heading {display: flex; justify-content: space-between; align-items: center; gap: 1rem; padding: .15rem .2rem .45rem; border-bottom: 1px solid #edf0f5;}
    .cc-heading-identity {display: flex; align-items: center; gap: .8rem;}
    .cc-agent-mark {display: grid; place-items: center; width: 44px; height: 44px; background: #eff4ff; color: #1d4ed8; border-radius: 12px; font-size: .8rem; font-weight: 750;}
    .cc-chat-heading h1 {font-size: 1.2rem !important; margin: 0;}
    .cc-chat-heading p {font-size: .8rem; color: var(--cc-muted); margin: .2rem 0 0;}
    .st-key-customer-history {padding: .4rem .3rem;}
    .st-key-customer-actions {padding-top: .4rem; border-top: 1px solid #edf0f5;}
    .cc-customer-footer {text-align: center; color: var(--cc-muted); font-size: .75rem; margin: 1.2rem 0;}
    .empty-state {text-align: center; padding: 2.8rem 1rem 1rem; max-width: 460px; margin: 0 auto;}
    .empty-state p {color: var(--cc-muted); font-size: .92rem;}
    .empty-mark {display: grid; place-items: center; border-radius: 16px; background: #eff4ff; color: var(--cc-accent); width: 56px; height: 56px; margin: 0 auto 1.1rem; font-size: 1rem; font-weight: 750;}
    .cc-suggestions {display: flex; gap: .6rem; flex-wrap: wrap; justify-content: center; margin: 1rem 0;}
    .cc-suggestions span {font-size: .8rem; border: 1px solid var(--cc-border); color: var(--cc-muted); padding: .4rem .65rem; border-radius: 20px;}
    button {min-height: 44px;}
    button:focus-visible, a:focus-visible, input:focus-visible, textarea:focus-visible {outline: 2px solid var(--cc-accent) !important; outline-offset: 3px;}
    button:disabled {cursor: not-allowed !important;}
    [data-testid="stFileUploader"] {border-radius: 10px;}
    [data-testid="stFileChipName"], [data-testid="stFileUploaderFileName"] {display: none !important;}
    [data-testid="stFileChip"]::before {content: "Tệp đã chọn"; font-size: .8rem;}
    [data-testid="stText"] {white-space: pre-wrap; overflow-wrap: anywhere;}
    code {overflow-wrap: anywhere;}
    @media (max-width: 1100px) and (min-width: 641px) {
        .block-container {padding: 1rem 1.3rem 2rem;}
        .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {flex-wrap: wrap !important;}
        .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {flex: 0 0 220px !important; min-width: 0;}
        .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {flex: 1 1 0 !important; min-width: 0;}
        .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {flex: 1 1 100% !important; width: 100% !important;}
    }
    @media (max-width: 640px) {
        .block-container {padding: .8rem .8rem 1.5rem;}
        .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {order: -1;}
        h1 {font-size: 1.5rem !important;}
        .st-key-product-header {gap: .3rem !important;}
        .st-key-product-header [data-testid="stPageLink"] a {padding: .5rem;}
        .cc-internal-caption span {display: block; margin: .3rem 0 0;}
        .cc-customer-brand {margin: .3rem 0 1rem;}
        .st-key-customer-surface {padding: .1rem;}
        .cc-chat-heading {align-items: flex-start; gap: .5rem;}
        .cc-chat-heading .source-badge {font-size: .6rem; max-width: 110px;}
        .cc-heading-identity {gap: .5rem;}
        .cc-agent-mark {width: 36px; height: 36px; flex-shrink: 0;}
        .cc-chat-heading h1 {font-size: 1.02rem !important;}
        .cc-message {max-width: 100%; gap: .4rem;}
        .cc-message-text {padding: .65rem .75rem;}
        .empty-state {padding: 1.5rem .4rem .5rem;}
        .source-badge {font-size: .65rem;}
        .st-key-product-header [data-testid="stPageLink"] a {font-size: .8rem;}
        .st-key-product-header [data-testid="stPopover"] button {font-size: .8rem; padding: .45rem .6rem;}
        .cc-internal-caption {margin-top: .85rem;}
    }
    @media (prefers-reduced-motion: reduce) {* {animation: none !important; transition: none !important;}}
    </style>''', unsafe_allow_html=True)
