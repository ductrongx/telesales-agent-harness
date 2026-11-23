"""W2 (design section 8): summarise a closed session from structured data. No LLM, deterministic.

The summary is built from what the tools returned and what the customer said, never from the
agent's own prose, so it cannot repeat something the agent merely claimed. It names no one:
no phone, address or customer name goes into the text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from langchain_core.messages import HumanMessage

from ecommerce_callcenter_agent.agent.checkout import tool_events
from ecommerce_callcenter_agent.agent.working import is_rejection, normalise
from ecommerce_callcenter_agent.memory.models import EpisodeOutcome

MAX_SUMMARY_CHARS = 300
#: An episode refuses a summary shorter than this ("reusable in a brief"), so a session with
#: nothing to say still has to produce a sentence of at least this length.
MIN_SUMMARY_CHARS = 20
_OUTCOME_PHRASE = {
    EpisodeOutcome.HEN_GOI_LAI: "khách hẹn gọi lại sau",
    EpisodeOutcome.CHOT_DON: "khách đã chốt đơn",
    EpisodeOutcome.TU_CHOI: "khách từ chối",
    EpisodeOutcome.CHUYEN_MAY: "đã chuyển nhân viên",
    EpisodeOutcome.KHAC: "không có nội dung đáng ghi nhận",
}
MAX_PRODUCTS = 2
_FAMILY = re.compile(r"\bhoi (?:vo|chong|nguoi nha|ong xa|ba xa|gia dinh)\b")
_QUOTE_TOOLS = {"pricing_get_quote", "pricing_quote_order"}
_PRICE_KEYS = ("final_price_vnd", "unit_price_vnd", "price_vnd")

#: A customer who puts the decision off in their own words ("để hỏi chồng"): noted in the
#: session summary as the open blocker. A summary line, not a decision anyone acts on.
_DEFERRAL = re.compile(
    r"\b(?:de (?:anh|chi|em|minh|toi|co|chu)?\s*(?:hoi|ban|tinh|suy nghi|can nhac|xem|"
    r"trao doi|coi)|hoi (?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa)|"
    r"suy nghi them|can nhac them|tinh sau|xem lai da|goi lai sau|nhan lai sau)\b")



@dataclass(frozen=True)
class SessionSummary:
    outcome: EpisodeOutcome
    text: str
    #: For tests and the trace: products, quoted, callback_at, order_id, blocker, handed_off.
    facts: dict = field(default_factory=dict)


def _name(event_name: str) -> str:
    return str(event_name or "").replace(".", "_")


def _product_name(sku: str) -> str:
    """The catalogue's name for a sku; the sku itself when the catalogue does not know it."""
    try:
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        product = default_resolver().product(sku)
        if product and product.get("name"):
            return str(product["name"])
    except Exception:
        pass
    return sku


def _price_of(data: dict) -> int | None:
    for key in _PRICE_KEYS:
        if isinstance(data.get(key), int) and not isinstance(data.get(key), bool):
            return data[key]
    for line in data.get("lines") or data.get("items") or []:
        if isinstance(line, dict):
            found = _price_of(line)
            if found is not None:
                return found
    return None


def _collect(state: dict) -> dict:
    products: list[str] = []
    quoted: list[tuple[str, int]] = []
    facts: dict = {"order_id": None, "callback_at": None, "handed_off": False}
    for event in tool_events(state):
        if not event.get("ok") or not isinstance(event.get("data"), dict):
            continue
        name, data, args = _name(event.get("name")), event["data"], event.get("args") or {}
        if name in _QUOTE_TOOLS:
            sku = str(data.get("sku") or args.get("sku") or "")
            if not sku:
                lines = args.get("lines") or []
                sku = str(lines[0].get("sku")) if lines and isinstance(lines[0], dict) else ""
            if sku:
                label = _product_name(sku)
                if label not in products:
                    products.append(label)
                price = _price_of(data)
                if price is not None:
                    quoted.append((label, price))
        elif name == "catalog_search":
            # A search lists candidates, not a choice: only a single hit says what it was about.
            items = data.get("items") or []
            if len(items) == 1 and isinstance(items[0], dict) and items[0].get("name"):
                label = str(items[0]["name"])
                if label not in products:
                    products.append(label)
        elif name == "order_create" and data.get("order_id"):
            facts["order_id"] = str(data["order_id"])
        elif name == "schedule_callback":
            facts["callback_at"] = str(data.get("callback_at") or args.get("callback_at") or "") \
                or facts["callback_at"]
        elif name == "handoff_transfer":
            facts["handed_off"] = True
    facts["products"] = products
    facts["quoted"] = quoted
    return facts


def _blocker(state: dict) -> str | None:
    for message in state.get("messages") or []:
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            flat = re.sub(r"[^\w\s]", " ", normalise(message.content))
            if _DEFERRAL.search(flat):
                return "hỏi người nhà" if _FAMILY.search(flat) else "cân nhắc thêm"
    return None


def _declined(state: dict) -> bool:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage) and isinstance(message.content, str):
            return is_rejection(message.content)
    return False


def _call_day(state: dict) -> str:
    try:
        return date.fromisoformat(str(state.get("call_date"))).strftime("%d/%m")
    except ValueError:
        return "?"


def _callback_label(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%d/%m %H:%M")
    except ValueError:
        return value


def _money(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def summarize_session(state: dict) -> SessionSummary:
    facts = _collect(state)
    facts["blocker"] = _blocker(state)
    declined = _declined(state)

    if facts["order_id"]:
        outcome = EpisodeOutcome.CHOT_DON
    elif facts["handed_off"]:
        outcome = EpisodeOutcome.CHUYEN_MAY
    elif facts["callback_at"] or facts["blocker"]:
        outcome = EpisodeOutcome.HEN_GOI_LAI
    elif declined:
        outcome = EpisodeOutcome.TU_CHOI
    else:
        outcome = EpisodeOutcome.KHAC

    day = _call_day(state)
    parts: list[str] = []
    told = {}
    for label, price in facts["quoted"]:
        told[label] = price  # the last price told for each product
    if facts["products"]:
        # A price belongs to the product it was told for; "báo 4.890.000đ" after two names
        # read as the price of either.
        parts.append("tư vấn " + ", ".join(
            f"{label} (báo {_money(told[label])}đ)" if label in told else label
            for label in facts["products"][:MAX_PRODUCTS]))
    if facts["order_id"]:
        parts.append(f"đã chốt đơn {facts['order_id']}")
    if facts["blocker"]:
        parts.append(f"khách hẹn {facts['blocker']}")
    if facts["callback_at"]:
        parts.append(f"hẹn gọi lại {_callback_label(facts['callback_at'])}")
    if facts["handed_off"]:
        parts.append("đã chuyển nhân viên")
    if declined and not facts["order_id"]:
        parts.append("khách từ chối")

    fallback = f"Cuộc {day}: {_OUTCOME_PHRASE[outcome]}."
    text = f"Cuộc {day}: " + ", ".join(parts) + "." if parts else fallback
    text = text[:MAX_SUMMARY_CHARS]
    try:
        from ecommerce_callcenter_agent.guardrails.pii import safe_text

        safe_text(text)
    except ValueError:
        text = fallback
    if len(text) < MIN_SUMMARY_CHARS:
        text = f"{text} Không có thêm chi tiết."
    return SessionSummary(outcome=outcome, text=text, facts=facts)
