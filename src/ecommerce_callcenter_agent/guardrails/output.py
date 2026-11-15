"""Validation and local customer-facing rendering of agent output."""
from __future__ import annotations

import re
from collections.abc import Mapping

from ecommerce_callcenter_agent.guardrails.pii import PIIVault


def _redact_display_data(value, vault, *, money=False):
    if isinstance(value, dict):
        return {key: _redact_display_data(
            item, vault, money=key.endswith("_vnd") or (money and key == "value"))
                for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_display_data(item, vault) for item in value]
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        if money and isinstance(value, int):
            return value
        text = str(value)
        redacted = vault.redact(text)
        return redacted if redacted != text else value
    return value


def render_chat_payload(value):
    """Protect chat display projections, never storage, IDs or rendered agent replies."""
    if isinstance(value, list):
        return [render_chat_payload(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: render_chat_payload(item) for key, item in value.items()}
    vault = PIIVault()
    for key in ("brief_snapshot", "memory", "customer_ref", "assigned_staff_id",
                "external_ticket_id"):
        if key in value:
            result[key] = _redact_display_data(value[key], vault)
    if value.get("sender_type") in {"customer", "staff"} and "content" in value:
        result["content"] = vault.redact(str(value["content"]))
    return result


#: "em đã cập nhật đơn sang màu đen", "đơn đã được đổi sang size 40": a change to an order,
#: which only an executed order update can make true.
_ORDER_UPDATED = re.compile(
    r"(?:\b(?:đã|vừa)\s+(?:cập nhật|đổi|sửa)\s+(?:lại\s+)?(?:giúp\s+\w+\s+)?đơn\b|"
    r"\bđơn\b[^.?!\n]{0,60}?\b(?:đã|vừa)\s+(?:được\s+)?(?:cập nhật|đổi|sửa)\b)", re.IGNORECASE)
_ORDER_CREATED = re.compile(
    r"(?:\b(?:đã|vừa)\s+(?:tạo|đặt)\s+(?:thành công\s+)?đơn\b|"
    r"\bđơn\s+hàng\s+(?:đã|vừa)\s+(?:được\s+)?(?:tạo|đặt)\b|"
    r"\bđơn\s+hàng\s+được\s+(?:tạo|đặt)\s+(?:thành công|rồi)\b|"
    # "Đơn <sản phẩm> ... đã được tạo/đặt/lên", "em đã lên đơn": same claim, other order.
    r"\bđơn\b[^.?!\n]{0,80}?\b(?:đã|vừa)\s+(?:được\s+)?(?:tạo|đặt|lên)\b(?!\s+(?:lịch|hẹn))|"
    r"\b(?:đã|vừa)\s+(?:lên|chốt)\s+đơn\b)", re.IGNORECASE)
_CURRENT_PRICE = re.compile(r"\bgiá\s+(?:hôm nay|hiện tại)\b", re.IGNORECASE)
_INVENTORY = re.compile(r"\b(?:còn hàng|còn tồn|hết hàng)\b", re.IGNORECASE)


def _successful_tools(state: Mapping) -> set[str]:
    """Names of tools that returned a usable result in this turn/session state."""
    successful: set[str] = set()
    for trace in state.get("tool_calls") or []:
        if not isinstance(trace, Mapping) or not isinstance(trace.get("name"), str):
            continue
        result = trace.get("result")
        if result is None:
            continue
        if isinstance(result, Mapping) and (result.get("ok") is False or result.get("error")):
            continue
        # Traces carry the stable business name (for example ``pricing.get_quote``),
        # not the transport/MCP method name (``pricing_get_quote``).
        successful.add(trace["name"])
    # ``tool_calls`` holds this turn only. A quote taken two turns ago in the same call is
    # the same business date and still evidence; read the call's paired tool history too.
    if state.get("messages"):
        from ecommerce_callcenter_agent.agent.checkout import tool_events

        for event in tool_events(dict(state)):
            if event["ok"] and isinstance(event.get("name"), str):
                successful.add(event["name"].replace("_", ".", 1))
    return successful


def grounded_output(reply: str, state: Mapping) -> str:
    """Fail closed for live commerce claims that require a successful tool result.

    This is deliberately narrow. Policy wording and ordinary product advice may be grounded
    in the RAG/context projections; only claims of a completed order, a *current* price, or
    live inventory are impossible to verify from those projections alone.
    """
    tools = _successful_tools(state)
    checks = (
        (_ORDER_CREATED, "order.create" not in tools,
         "Em chưa có kết quả tạo đơn được xác minh. Em sẽ kiểm tra lại trước khi xác nhận ạ."),
        (_CURRENT_PRICE, not ({"pricing.get_quote", "pricing.quote_order"} & tools),
         "Em chưa có báo giá hiện hành được xác minh. Em cần tra cứu lại giá trước khi xác nhận ạ."),
        (_ORDER_UPDATED, "order.update" not in tools,
         "Em chưa có kết quả cập nhật đơn được xác minh. Em sẽ kiểm tra lại trước khi xác nhận ạ."),
        (_INVENTORY, "inventory.check" not in tools,
         "Em chưa có kết quả tồn kho được xác minh. Em cần kiểm tra lại trước khi xác nhận ạ."),
    )
    for pattern, unsupported, fallback in checks:
        if not unsupported or not pattern.search(reply):
            continue
        # Remove only the sentences making the unverified claim; the advice around them
        # (which product fits, a question back to the customer) is still the answer.
        kept = [sentence for sentence in re.split(r"(?<=[.!?])\s+", reply)
                if sentence.strip() and not pattern.search(sentence)]
        reply = " ".join(kept).strip()
        if not reply:
            return fallback
    return reply


def validate_output(reply: object, state: Mapping | None = None) -> str:
    """Require final text and ground live-commerce assertions in tool evidence."""
    if not isinstance(reply, str):
        raise TypeError("Agent loop phải kết thúc bằng phản hồi text.")
    if not reply.strip():
        raise ValueError("Agent loop phải kết thúc bằng phản hồi không rỗng.")
    return grounded_output(reply, state) if state is not None else reply


def render_output(vault, text: str) -> str:
    """Restore known display data, retaining partial masks on sensitive identifiers."""
    return vault.render_customer(text)


def owner_decision(owner: str, epoch: int, latest_owner: str, latest_epoch: int,
                   latest_version: int, turn_version: int) -> tuple[str, bool]:
    """Return the effective owner and whether this graph branch may commit."""
    effective_owner = owner
    if latest_epoch == epoch and latest_owner != "agent":
        effective_owner = latest_owner
    valid = (effective_owner == "agent" and latest_epoch == epoch
             and latest_version == turn_version)
    return effective_owner, valid
