"""C.6 Copilot: the agent drafts, a staff member answers the customer.

Only the copilot graph (``build_graph(copilot=True)``) contains the ``confirm`` node defined
here; the automatic graph and the evaluation runner never pass through it.

* A *write* tool (order, callback, transfer, data deletion) does not run while a reply is being
  drafted. ``confirm`` stops the graph with LangGraph's ``interrupt()`` and the pending
  proposal lives in the checkpoint; the staff member approves (optionally editing the
  editable parameters) or refuses with a reason, and the graph resumes from there.
* Read tools run as usual, so the draft carries the same evidence an automatic reply would.
* ``check_reply`` reads a sentence a person is about to send: no model call, rules only.
"""
from __future__ import annotations

import re
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState

#: Tools that change something outside the conversation. Read tools are not listed.
WRITE_TOOLS = frozenset({
    "order_create", "order_update", "schedule_callback", "handoff_transfer", "privacy_delete_data",
})

#: How a proposed action is named to the staff member.
ACTION_LABELS = {
    "order_create": "Tạo đơn hàng",
    "order_update": "Cập nhật đơn hàng",
    "schedule_callback": "Đặt lịch gọi lại",
    "handoff_transfer": "Chuyển máy cho nhân viên",
    "privacy_delete_data": "Xóa dữ liệu khách hàng",
}

#: Parameters a staff member may change on the action card. Product and price stay read-only:
#: they come from the quote, and a different product needs a new quote, not an edit.
EDITABLE_PARAMS = frozenset({
    "qty", "quantity", "payment", "payment_method", "address", "delivery_address",
    "shipping_address", "callback_at", "note", "reason",
})

#: Vietnamese labels of the findings ``check_reply`` reports.
FINDING_LABELS = {
    "unsupported_figure": "Con số chưa có căn cứ (giá, %, thời hạn, ngày)",
    "freeship_claim": "Nói miễn phí vận chuyển khi báo giá không miễn phí",
    "warranty_conflict": "Thời hạn bảo hành khác catalog",
    "order_size_claim": "Khẳng định size trên đơn khi chưa có căn cứ",
    "internal_leak": "Lộ thông tin nội bộ (hệ thống, công cụ, CRM…)",
    "action_unproven": "Nói đã làm (lên đơn, đặt lịch, chuyển máy…) khi chưa làm",
    "live_claim_unproven": "Khẳng định giá hiện hành, tồn kho hoặc đơn hàng chưa được xác minh",
    "cod_over_limit": "COD cho đơn trên 10.000.000đ (chính sách không cho phép)",
    "asks_known": "Hỏi lại thông tin khách đã cung cấp",
}


class BadEdit(ValueError):
    """An edit names an action or a parameter that cannot be changed."""


def proposal(call: dict) -> dict:
    """The action card: what the agent wants to do and with which parameters."""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    return {
        "id": call["id"], "name": call["name"],
        "label": ACTION_LABELS.get(call["name"], call["name"]),
        "args": args,
        "editable": sorted(key for key in args if key in EDITABLE_PARAMS),
    }


def pending_writes(message) -> list[dict]:
    return [call for call in getattr(message, "tool_calls", None) or []
            if call.get("name") in WRITE_TOOLS]


def validate_edits(actions: list[dict], edits: dict | None) -> dict[str, dict]:
    """Check ``{action id: {param: value}}`` against the proposal; raise ``BadEdit``."""
    if not edits:
        return {}
    if not isinstance(edits, dict):
        raise BadEdit("edits must be an object")
    by_id = {action["id"]: action for action in actions}
    clean: dict[str, dict] = {}
    for action_id, params in edits.items():
        action = by_id.get(action_id)
        if action is None or not isinstance(params, dict):
            raise BadEdit(f"unknown action {action_id}")
        for key, value in params.items():
            if key not in EDITABLE_PARAMS or key not in action["args"]:
                raise BadEdit(f"{key} is not editable")
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                raise BadEdit(f"{key} must be text or a number")
            if isinstance(value, str) and not value.strip():
                raise BadEdit(f"{key} must not be blank")
            if key in {"qty", "quantity"} and (not isinstance(value, int) or value < 1):
                raise BadEdit(f"{key} must be a positive integer")
        clean[action_id] = dict(params)
    return clean


async def confirm_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    """Hold write tools for the staff member's decision; let read-only batches through."""
    message = state["messages"][-1]
    writes = pending_writes(message)
    if not writes:
        return {}
    decision = interrupt({"kind": "action", "actions": [proposal(call) for call in writes]})
    decision = decision if isinstance(decision, dict) else {}
    if decision.get("approve"):
        edits = decision.get("edits") or {}
        if not edits:
            return {}
        calls = [{**call, "args": {**call["args"], **edits.get(call["id"], {})}}
                 if call["id"] in edits else call for call in message.tool_calls]
        return {"messages": [AIMessage(
            id=message.id, content=message.content, tool_calls=calls,
            invalid_tool_calls=message.invalid_tool_calls,
            additional_kwargs={**message.additional_kwargs, "staff_edited": True})]}
    reason = str(decision.get("reason") or "").strip()
    note = ("Nhân viên không duyệt thao tác này" + (f": {reason}" if reason else "") +
            ". Không gọi lại công cụ này trong lượt; trả lời khách theo hướng khác.")
    orchestration = dict(state["orchestration"])
    # Every call of the batch is paired, so the history never holds an unanswered call.
    orchestration.update(next_action=None, tool_outcomes=[{
        "id": call["id"], "name": call["name"], "payload": {
            "ok": False, "error": {"kind": "validation", "code": "staff_rejected", "message": note}},
    } for call in [*message.tool_calls, *message.invalid_tool_calls]])
    return {"orchestration": orchestration}


# ------------------------------------------------------------------ pre-send check

_COD = re.compile(r"\b(?:cod|thu hộ|nhận hàng (?:rồi )?(?:mới )?(?:trả|thanh toán))\b", re.I)
_NEGATED_COD = re.compile(r"\b(?:không|chưa|không thể|không áp dụng)\b[^.!?]{0,30}\b(?:cod|thu hộ)\b", re.I)
_MONEY = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+)\s*(?:đ|đồng|vnđ|vnd)?", re.I)
COD_LIMIT_VND = 10_000_000


def _finding(code: str, detail: str = "", *, severity: str = "error") -> dict:
    return {"code": code, "label": FINDING_LABELS.get(code, code), "detail": detail,
            "severity": severity}


def check_reply(text: str, state: dict | None) -> list[dict]:
    """Problems in a sentence a person is about to send, against this call's evidence."""
    from ecommerce_callcenter_agent.agent.action_claims import ground_actions
    from ecommerce_callcenter_agent.agent.persona import _INTERNAL
    from ecommerce_callcenter_agent.agent.verifier import unsupported_claims
    from ecommerce_callcenter_agent.guardrails.output import grounded_output

    state = dict(state or {})
    state.setdefault("messages", [])
    findings: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(code: str, detail: str, severity: str = "error") -> None:
        if (code, detail) not in seen:
            seen.add((code, detail))
            findings.append(_finding(code, detail, severity=severity))

    for leak in _INTERNAL.finditer(text):
        add("internal_leak", leak.group().strip())
    try:
        claims = unsupported_claims(text, state)
    except Exception:  # a rule failing must not block the person from answering
        claims = []
    for claim in claims:
        code = ("freeship_claim" if claim.kind == "pricing:freeship" else
                "warranty_conflict" if claim.kind.startswith("catalog:") else
                "order_size_claim" if claim.kind == "order:size" else "unsupported_figure")
        add(code, claim.sentence.strip())
    try:
        _, kinds = ground_actions(text, state)
    except Exception:
        kinds = []
    for kind in kinds:
        add("action_unproven", kind)
    try:
        if grounded_output(text, state).strip() != text.strip():
            add("live_claim_unproven", text.strip()[:200])
    except Exception:
        pass
    if _COD.search(text) and not _NEGATED_COD.search(text):
        for match in _MONEY.finditer(text):
            if int(match.group(1).replace(".", "")) > COD_LIMIT_VND:
                add("cod_over_limit", match.group().strip())
                break
    try:
        from ecommerce_callcenter_agent.agent.ask_guard import drop_redundant_questions

        if drop_redundant_questions(text, state).strip() != text.strip():
            add("asks_known", text.strip()[:200], "warning")
    except Exception:
        pass
    return findings


def blocking(findings: list[dict]) -> bool:
    return any(item.get("severity") == "error" for item in findings)


def evidence(state: dict | None, turn_id: str | None) -> dict[str, Any]:
    """What the draft stands on: the tools of this turn and the policy passages retrieved."""
    import json
    from langchain_core.messages import ToolMessage

    state = state or {}
    tools = []
    for message in state.get("messages") or []:
        if isinstance(message, ToolMessage) and message.additional_kwargs.get("turn_id") == turn_id:
            try:
                payload = json.loads(message.content)
            except (TypeError, ValueError):
                payload = message.content
            tools.append({"name": message.name, "ok": message.status != "error", "result": payload})
    policy = [{"title": item.get("title") or item.get("source") or "",
               "content": str(item.get("content") or "")[:400]}
              for item in ((state.get("retrieval_context") or {}).get("policy") or {}).get("items") or []
              if isinstance(item, dict)][:3]
    return {"tools": tools, "policy": policy}
