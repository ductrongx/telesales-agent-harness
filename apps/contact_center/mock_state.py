"""UI-only handoff state. Never serialized into API requests or backend identity."""
from __future__ import annotations

import copy

from .fixtures import CASES


def _default_case(key: str) -> dict:
    case = CASES[key]
    return {
        "status": "idle",
        "owner": None,
        "messages": [],
        "outcome": None,
        "feedback": None,
    }


def state() -> dict:
    import streamlit as st
    if "mock_handoff" not in st.session_state:
        st.session_state["mock_handoff"] = {key: _default_case(key) for key in CASES}
    return st.session_state["mock_handoff"]


def ensure_case(key: str) -> dict:
    data = state()
    if key not in data:
        data[key] = _default_case(key)
    return data[key]


def request_staff(key: str) -> None:
    case = ensure_case(key)
    if case["status"] == "idle":
        case["status"] = "queued"


def accept_staff(key: str, owner: str = "Tư vấn viên demo") -> None:
    case = ensure_case(key)
    if case["status"] == "queued":
        case["status"] = "accepted"
        case["owner"] = owner


def send_customer(key: str, text: str) -> None:
    case = ensure_case(key)
    if case["status"] in {"queued", "accepted"} and text.strip():
        case["messages"].append({"role": "Khách hàng", "text": text.strip()})


def send_staff(key: str, text: str) -> None:
    case = ensure_case(key)
    if case["status"] == "accepted" and text.strip():
        case["messages"].append({"role": "Nhân viên", "text": text.strip()})


def complete(key: str, outcome: str, feedback: str) -> None:
    case = ensure_case(key)
    if case["status"] == "accepted":
        case["status"] = "completed"
        case["outcome"] = outcome
        case["feedback"] = feedback.strip() or None


def display_messages(key: str) -> list[dict]:
    return copy.deepcopy(ensure_case(key)["messages"])
