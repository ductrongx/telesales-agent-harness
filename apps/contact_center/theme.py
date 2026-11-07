"""A restrained CRM design system, preserving native control semantics and focus."""
import streamlit as st


def apply_theme() -> None:
    st.markdown('''<style>
    :root {
      --cc-accent:#2563eb; --cc-fg:#172334; --cc-muted:#52627a;
      --cc-surface:#fff; --cc-border:#dce4ee; --cc-soft:#eef4ff;
      --cc-navy:#13233b; --cc-green:#067647; --cc-amber:#96540d;
      --cc-red:#b42318; --cc-radius:14px;
    }
    .stApp {background:#f4f7fb; color:var(--cc-fg); font-family:'Segoe UI',Arial,sans-serif;}
    .block-container {max-width:1660px; padding:1.1rem 1.7rem 2.5rem;}
    [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stSidebar"],
    [data-testid="stSidebarCollapsedControl"], #MainMenu, footer {display:none!important;}
    h1 {font-size:1.85rem!important; letter-spacing:-.045rem; font-weight:750!important; padding:0!important;}
    h2 {font-size:1.25rem!important; letter-spacing:-.02rem;}
    h3 {font-size:1.05rem!important;}
    p,label {line-height:1.6;}
    [data-testid="stCaptionContainer"] {color:var(--cc-muted); font-size:.85rem;}
    .cc-eyebrow {color:var(--cc-accent);font-size:.72rem;font-weight:750;letter-spacing:.11rem;text-transform:uppercase;margin:.3rem 0;}
    .cc-page-heading {display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.3rem 0 .4rem;}
    .cc-page-title {margin:0!important;}
    .cc-page-subtitle {color:var(--cc-muted);font-size:.94rem;margin:.35rem 0 0;max-width:70ch;}
    .st-key-product-header {background:var(--cc-navy);border-radius:16px;padding:.8rem 1.1rem;margin-bottom:.55rem;gap:1rem!important;}
    .cc-brand {display:flex;align-items:center;gap:.7rem;color:#fff;font-size:1.14rem;font-weight:750;white-space:nowrap;}
    .cc-logo {display:grid;place-items:center;background:#3974f5;color:#fff;width:36px;height:36px;border-radius:10px;font-weight:800;font-size:1.2rem;flex-shrink:0;}
    .cc-brand-caption {display:block;font-size:.65rem;letter-spacing:.12rem;color:#c5d5eb;font-weight:500;}
    .st-key-product-header [data-testid="stPageLink"] a {color:#dce7f6!important;min-height:44px;padding:.55rem .8rem;border-radius:8px;white-space:nowrap;font-weight:600;}
    .st-key-product-header [data-testid="stPageLink"] a * {color:#eaf1ff!important;}
    .st-key-product-header [data-testid="stPopover"] button * {color:#fff!important;}
    .st-key-product-header [data-testid="stPageLink"] a[aria-current="page"] {background:#2b4263;color:#fff!important;}
    .st-key-product-header [data-testid="stPopover"] button {border-color:#58718e;color:#fff;background:transparent;}
    .cc-shell-note {font-size:.77rem;color:var(--cc-muted);margin:-.2rem 0 .5rem;}
    .cc-badge,.source-badge {display:inline-flex;align-items:center;gap:.4rem;padding:.3rem .62rem;border-radius:6px;font-size:.75rem;font-weight:650;line-height:1.5;white-space:normal;}
    .cc-badge-blue {background:#eaf1ff;color:#1d4ed8;}
    .cc-badge-green {background:#e8f6ee;color:var(--cc-green);}
    .cc-badge-amber {background:#fff3df;color:var(--cc-amber);}
    .cc-badge-gray,.source-badge {background:#edf1f6;color:#46576d;}
    .cc-badge-red {background:#feeceb;color:var(--cc-red);}
    .cc-section-label {font-size:.73rem;letter-spacing:.075rem;font-weight:750;color:var(--cc-muted);margin:.25rem 0 .8rem;}
    .cc-panel-title {font-size:1rem;font-weight:700;margin:.4rem 0 .7rem;}
    .cc-card {background:var(--cc-surface);border:1px solid var(--cc-border);border-radius:var(--cc-radius);padding:1.1rem;}
    .cc-stat-grid {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:.3rem 0 1rem;}
    .cc-stat {background:#fff;border:1px solid var(--cc-border);border-radius:12px;padding:.85rem 1rem;min-width:0;}
    .cc-stat-value {font-size:1.65rem;font-weight:750;letter-spacing:-.04rem;font-variant-numeric:tabular-nums;}
    .cc-stat-label {font-size:.8rem;color:var(--cc-muted);margin-top:.1rem;}
    [data-testid="stVerticalBlockBorderWrapper"] {border-color:var(--cc-border)!important;}
    .st-key-workspace-list,.st-key-workspace-conversation,.st-key-workspace-memory {background:#fff;border-radius:var(--cc-radius);}
    .st-key-workspace-list button p {text-align:left;white-space:normal;line-height:1.45;}
    .st-key-workspace-list button {justify-content:flex-start;}
    .st-key-workspace-list [data-testid="stButton"] button {padding:.7rem .75rem;border-radius:10px;}
    .cc-list-preview {font-size:.82rem;color:var(--cc-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
    [data-testid="stTabs"] {min-width:0;}
    [data-testid="stTabs"] button {min-height:42px;}
    .cc-journey {display:flex;gap:.5rem;margin:.6rem 0 1rem;flex-wrap:wrap;}
    .cc-step {background:#f0f3f7;color:#52627a;font-size:.75rem;padding:.4rem .65rem;border-radius:7px;}
    .cc-step-active {background:#eaf1ff;color:#1d4ed8;font-weight:700;}
    .cc-step-done {background:#e8f6ee;color:#067647;}
    .cc-brief {background:#f0f5ff;border-left:3px solid var(--cc-accent);padding:.85rem 1rem;border-radius:0 10px 10px 0;}
    .cc-message {display:flex;align-items:flex-start;gap:.65rem;margin:.9rem 0;max-width:91%;}
    .cc-avatar {display:grid;place-items:center;flex:0 0 32px;height:32px;background:#eaf0f8;color:#385376;font-size:.65rem;font-weight:750;border-radius:10px;}
    .cc-message-body {min-width:0;}
    .cc-message-author {font-size:.76rem;font-weight:600;color:var(--cc-muted);margin-bottom:.3rem;display:flex;gap:.7rem;align-items:center;}
    .cc-message-author span {font-size:.69rem;font-weight:400;color:#68778c;}
    .cc-message-text {font-size:.95rem;line-height:1.65;background:#f0f3f8;padding:.75rem .9rem;border-radius:0 12px 12px 12px;white-space:pre-wrap;overflow-wrap:anywhere;}
    .cc-message-customer {margin-left:auto;flex-direction:row-reverse;}
    .cc-message-customer .cc-message-author {justify-content:flex-end;}
    .cc-message-customer .cc-message-text {background:#2563eb;color:#fff;border-radius:12px 0 12px 12px;}
    .cc-message-customer .cc-avatar {background:#e7efff;color:#1d4ed8;}
    .cc-message-staff .cc-avatar {background:#e5f5ee;color:#067647;}
    .cc-message-staff .cc-message-text {background:#edf8f2;border:1px solid #d1eadd;}
    .cc-empty,.empty-state {text-align:center;padding:2.4rem 1rem;max-width:460px;margin:0 auto;}
    .cc-empty p,.empty-state p {font-size:.93rem;line-height:1.7;color:var(--cc-muted);}
    .cc-empty-mark {display:grid;place-items:center;width:48px;height:48px;background:#eaf1ff;color:#2563eb;border-radius:14px;margin:0 auto 1rem;font-weight:800;font-size:1.2rem;}
    .st-key-customer-surface {background:#fff;border-radius:20px!important;box-shadow:0 12px 40px #17233408;}
    .st-key-customer-history {padding:.2rem .25rem;}
    .cc-customer-brand {display:flex;gap:.7rem;align-items:center;font-weight:750;color:var(--cc-fg);}
    .cc-customer-brand .cc-brand-caption {color:var(--cc-muted);letter-spacing:0;font-size:.78rem;}
    .cc-customer-footer {text-align:center;color:var(--cc-muted);font-size:.78rem;padding:1rem 0;}
    .cc-demo-note {background:#f0f5ff;border:1px solid #d8e5ff;border-radius:10px;padding:.8rem 1rem;color:#36567e;font-size:.85rem;line-height:1.6;}
    button {min-height:44px;touch-action:manipulation;}
    button,a {transition:background-color .15s ease,border-color .15s ease;}
    button:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible {outline:3px solid var(--cc-accent)!important;outline-offset:3px;}
    button:disabled {cursor:not-allowed!important;}
    [data-testid="stText"] {white-space:pre-wrap;overflow-wrap:anywhere;}
    code {overflow-wrap:anywhere;}
    [data-testid="stMetricValue"] {font-variant-numeric:tabular-nums;}
    [data-testid="stFileChipName"],[data-testid="stFileUploaderFileName"] {display:none!important;}
    [data-testid="stFileChip"]::before {content:"Tệp đã chọn";font-size:.8rem;}
    @media(min-width:768px) and (max-width:1100px) {
      .block-container {padding:1rem;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {flex-wrap:wrap!important;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {flex:0 0 230px!important;min-width:0;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {flex:1 1 0!important;min-width:0;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {flex:1 1 100%!important;}
    }
    @media(max-width:767px) {
      .block-container {padding:.7rem .7rem 2rem;}
      [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]) {flex-direction:column!important;flex-wrap:nowrap!important;}
      [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 auto!important;width:100%!important;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {flex-direction:column!important;flex-wrap:nowrap!important;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {flex:1 1 100%!important;width:100%!important;}
      .st-key-workspace-regions > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {order:-1;}
      .st-key-product-header {border-radius:12px;gap:.35rem!important;padding:.65rem;flex-wrap:wrap!important;}
      .st-key-product-header [data-testid="stPageLink"] a {padding:.45rem .5rem;font-size:.83rem;}
      .cc-brand {font-size:1rem;}
      .cc-brand-caption {font-size:.58rem;}
      .cc-page-heading {align-items:flex-start;flex-wrap:wrap;gap:.5rem;}
      h1 {font-size:1.5rem!important;}
      .cc-page-subtitle {font-size:.88rem;}
      .cc-stat-grid {grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;}
      .cc-stat {padding:.7rem;}
      .cc-stat-value {font-size:1.4rem;}
      .cc-message {max-width:100%;gap:.4rem;}
      .cc-message-text {padding:.7rem;font-size:1rem;}
      .cc-empty {padding:1.5rem .5rem;}
      [data-testid="stHorizontalBlock"] {min-width:0;}
      [data-testid="stColumn"] {min-width:0!important;}
    }
    @media(prefers-reduced-motion:reduce) {* {animation:none!important;transition:none!important;scroll-behavior:auto!important;}}
    </style>''', unsafe_allow_html=True)
