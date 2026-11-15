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


_ORDER_CREATED = re.compile(
    r"(?:\b(?:đã|vừa)\s+(?:tạo|đặt)\s+(?:thành công\s+)?đơn\b|"
    r"\bđơn\s+hàng\s+(?:đã\s+)?(?:được\s+)?(?:tạo|đặt)\b)", re.IGNORECASE)
_CURRENT_PRICE = re.compile(r"\bgiá\s+(?:hôm nay|hiện tại)\b", re.IGNORECASE)
#: Any claim about whether stock exists, positive or negative. The negative half was
#: missing, and that is the whole of the defect: the agent said "không có sẵn ... trong
#: catalog" and "không có ... trong kho" about variants holding 5 and 9 units, and both
#: sentences passed a guard watching only for "còn hàng" and "hết hàng". A guard whose
#: coverage depends on which synonym the model reached for is not a guard.
#:
#: Every alternative is anchored on a word that makes the sentence about availability,
#: which a first attempt was not, and five recorded replies showed why. A bare "không
#: còn" caught "không còn chương trình giảm 500k" and "không còn phí 20.000đ" -- a promo
#: and a fee, neither of them stock. A negation allowed to sit several tokens from "tồn
#: kho" caught "chưa thể kiểm tra giá và tồn kho", where the agent was saying it had
#: *not* checked, and also "máy lọc không khí ... giá, tồn kho", because this catalog
#: sells an air purifier and "không" is inside its name. Hence "không/chưa có", never a
#: bare "không", and a named subject after "hết".
_INVENTORY = re.compile(
    r"\b(?:còn hàng|còn tồn|hết hàng|không còn hàng|không có hàng|chưa có hàng"
    r"|không có sẵn|chưa có sẵn|đang hết)\b"
    r"|\bhết\s+(?:hàng|size|màu|mẫu|rồi)\b"
    r"|(?:không|chưa)\s+có\s+(?:\S+\s+){0,8}?(?:trong\s+kho|tồn\s+kho)",
    re.IGNORECASE)

#: A claim that the product is not carried at all, which is a different assertion from
#: stock and takes different evidence. Same anchoring rule: "không/chưa có", so that a
#: sentence merely mentioning the catalog is not read as denying something is in it.
_NOT_IN_CATALOG = re.compile(
    r"(?:không|chưa|chẳng)\s+có\s+(?:\S+\s+){0,8}?"
    r"(?:catalog|danh\s+mục|danh\s+sách\s+sản\s+phẩm)",
    re.IGNORECASE)


def _traces(state: Mapping) -> list[Mapping]:
    """Tool traces from this turn that returned a usable result."""
    usable: list[Mapping] = []
    for trace in state.get("tool_calls") or []:
        if not isinstance(trace, Mapping) or not isinstance(trace.get("name"), str):
            continue
        result = trace.get("result")
        if result is None:
            continue
        if isinstance(result, Mapping) and result.get("ok") is False:
            continue
        usable.append(trace)
    return usable


def _successful_tools(state: Mapping) -> set[str]:
    """Names of tools that returned a usable result in this turn/session state."""
    # Traces carry the stable business name (for example ``pricing.get_quote``), not the
    # transport/MCP method name (``pricing_get_quote``).
    return {trace["name"] for trace in _traces(state)}


#: Everything besides ``sku`` that narrows a catalog search. Filters are conjunctive,
#: so any one of these can empty a result on its own -- which means the search says
#: nothing about whether the sku exists.
_NARROWING_ARGS = ("query", "category", "max_price_vnd", "min_room_area_m2")


def _proves_absence(state: Mapping) -> bool:
    """Whether anything here actually shows the sku is not carried.

    A free-text ``catalog.search`` miss does not. Matching is token-AND substring over
    name, brand, category and SKU with no accent folding, so "urban classic trắng 38"
    returns nothing for a product that exists in three colours -- the catalog stores
    "trang", and 38 is in no parent SKU. Treating that as proof of absence is the bug
    this function prevents; without it, widening the stock pattern would only move the
    ungrounded claim from "trong kho" to "trong catalog".

    A sku probe only proves absence when **nothing else narrowed it**. The agent called
    ``catalog.search(sku="SKU-SN-CAS-38-XAM", query=..., category="giay")`` and got
    nothing: the sku is real with nine units in stock, and what emptied the result was
    a category that is not a prefix of "thoi-trang/giay". An earlier version of this
    function accepted any empty search carrying a ``sku`` argument, so it would have
    certified a product that exists.

    What does prove it: a sku-only search that came back empty, or an
    ``inventory.check`` that did not recognise the sku.
    """
    for trace in _traces(state):
        result = trace.get("result")
        if not isinstance(result, Mapping):
            continue
        args = trace.get("args") if isinstance(trace.get("args"), Mapping) else {}
        if (trace["name"] == "catalog.search" and args.get("sku")
                and not result.get("items")
                and not any(args.get(name) for name in _NARROWING_ARGS)):
            return True
        if trace["name"] == "inventory.check" and result.get("error") == "unknown_sku":
            return True
    return False


def grounded_output(reply: str, state: Mapping) -> str:
    """Fail closed for live commerce claims that require a successful tool result.

    This is deliberately narrow. Policy wording and ordinary product advice may be grounded
    in the RAG/context projections; only claims of a completed order, a *current* price, or
    live inventory are impossible to verify from those projections alone.
    """
    tools = _successful_tools(state)
    if _ORDER_CREATED.search(reply) and "order.create" not in tools:
        return "Tôi chưa có kết quả tạo đơn được xác minh. Tôi sẽ kiểm tra lại trước khi xác nhận."
    if _CURRENT_PRICE.search(reply) and not ({"pricing.get_quote", "pricing.quote_order"} & tools):
        return "Tôi chưa có báo giá hiện hành được xác minh. Tôi cần tra cứu lại giá trước khi xác nhận."
    # Checked before the stock rule: "không có trong catalog" is an availability claim
    # too, and an unrecognised sku grounds it where an inventory count never could.
    if _NOT_IN_CATALOG.search(reply) and not _proves_absence(state):
        return ("Tôi chưa xác minh được sản phẩm này có trong danh mục hay không. "
                "Tôi cần tra cứu lại theo mã sản phẩm trước khi xác nhận.")
    # Stock is inventory's answer alone. A sku the catalog does not carry cannot be in
    # stock either, but that is a different claim with different evidence, and letting
    # a catalog probe ground a stock sentence would put the two back together.
    if _INVENTORY.search(reply) and "inventory.check" not in tools:
        return "Tôi chưa có kết quả tồn kho được xác minh. Tôi cần kiểm tra lại trước khi xác nhận."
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
