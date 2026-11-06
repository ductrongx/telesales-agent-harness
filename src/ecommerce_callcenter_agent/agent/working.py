"""Working memory: what this session has heard, and how sure it is of each piece."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

SESSION_SCOPE = "session:self"
PRODUCT_SCOPED = frozenset({"color", "size", "variant_sku", "qty"})
PRODUCT_NAMING = frozenset({"sku"})
NEVER_RECORD = frozenset({"phone_ref", "zalo_id_ref", "fb_id_ref", "speaker_changed"})
PRODUCT_SLOT = f"{SESSION_SCOPE}/product"
MAX_PROJECTED = 12
MAX_VALUE_CHARS = 80
MAX_EVIDENCE = 3
MAX_EVIDENCE_CHARS = 200
_AFFIRM = re.compile(
    r"\b(?:dung roi|dung the|chinh xac|phai roi|dong y|dung|phai|vang|u|um|uh|"
    r"ok|oke|okay|chot)\b")

_NEGATED_AFFIRM = re.compile(r"\bkhong (?:phai|dung|co|can)\b")
_NEGATE = re.compile(r"\b(?:khong|ko|chua|sai|thoi|doi|khac|nham)\b")
_ASKING = re.compile(r"\b(?:dung khong|phai khong|dung chu|co phai)\b")
_DIRECTIVE = re.compile(r"\b(?:doi sang|doi qua|doi thanh|lay|chon|chot|dat)\b")
_AFFIRM_MAX_CHARS = 48


_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def normalise(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace. Matching only, never storage."""
    folded = unicodedata.normalize("NFD", (text or "").translate(_DSTROKE))
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def is_affirmation(text: str) -> bool:
    """Did this turn answer yes?"""
    flat = normalise(text)
    if not flat or len(flat) > _AFFIRM_MAX_CHARS:
        return False
    if flat.endswith("?") or _ASKING.search(flat):
        return False
    return bool(_AFFIRM.search(flat)) and not _NEGATE.search(flat)


def is_rejection(text: str) -> bool:
    """Did this turn answer no? Also short, and also not a question."""
    flat = normalise(text)
    if not flat or len(flat) > _AFFIRM_MAX_CHARS:
        return False
    if flat.endswith("?") or _ASKING.search(flat):
        return False
    if _NEGATED_AFFIRM.search(flat):
        return True
    return bool(_NEGATE.search(flat)) and not _AFFIRM.search(flat)


def _is_decision(source_text: str) -> bool:
    """Was the value named as a choice? Evidence is the entity's own quote."""
    return bool(_DIRECTIVE.search(normalise(source_text)))


def says_amount(text: str, amount: int) -> str | None:
    """The sentence in which this text states that amount, or None."""
    if amount < 0:
        return None
    target = str(amount)
    for sentence in re.split(r"(?<=[.!?\n])\s+", text or ""):
        digits = re.sub(r"(?<=\d)[.,\s](?=\d)", "", sentence)
        if re.search(rf"(?<!\d){re.escape(target)}(?!\d)", digits):
            return sentence.strip()[:MAX_EVIDENCE_CHARS]
    return None


def _mentions(text: str, value: Any) -> bool:
    """Does this text carry the value's surface?"""
    flat = normalise(text)
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return re.search(rf"(?<!\d){re.escape(str(value))}(?!\d)", flat) is not None
    surface = normalise(str(value))
    return bool(surface) and surface in flat


def _slot_ref(name: str, product: str | None) -> str | None:
    """Where this name belongs, or ``None`` when it cannot be placed."""
    if name in PRODUCT_SCOPED:
        return f"product:{product}/{name}" if product else None
    return f"{SESSION_SCOPE}/{name}"


def _current_product(slots: dict) -> str | None:
    slot = slots.get(PRODUCT_SLOT)
    return str(slot["value"]) if slot and slot.get("value") else None


def _previous_agent_question(state: dict) -> str | None:
    """The last thing the agent said before this turn, if it was a closed question."""
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        if not isinstance(message, AIMessage) or message.tool_calls:
            continue
        if message.additional_kwargs.get("turn_id") == turn_id:
            continue
        text = message.content if isinstance(message.content, str) else ""
        flat = normalise(text)
        return text if flat.endswith("?") or _ASKING.search(flat) else None
    return None


def _current_message(state: dict) -> str:
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage) \
                and message.additional_kwargs.get("turn_id") == turn_id \
                and isinstance(message.content, str):
            return message.content
    return ""


def _with_evidence(slot: dict, fragment: str) -> list[str]:
    """Append a justification without letting a retried turn grow the list."""
    quote = fragment.strip()[:MAX_EVIDENCE_CHARS]
    existing = [item for item in slot.get("evidence") or [] if item != quote]
    return [*existing, quote][-MAX_EVIDENCE:]


def observe_slots(state: dict) -> dict:
    """Read this turn and return the working_slots/confirmed_slots patch."""
    slots = {ref: dict(slot) for ref, slot in (state.get("working_slots") or {}).items()}
    turn_id = state.get("turn_id") or ""
    message = _current_message(state)

    question = _previous_agent_question(state)
    if question:
        for slot in slots.values():
            if slot["status"] == "stated" and _mentions(question, slot["value"]):
                slot["status"] = "pending"
                slot["evidence"] = _with_evidence(slot, question)

    awaiting = [ref for ref, slot in slots.items() if slot["status"] == "pending"]
    if len(awaiting) == 1:
        ref = awaiting[0]
        if is_affirmation(message):
            slots[ref]["status"] = "confirmed"
            slots[ref]["evidence"] = _with_evidence(slots[ref], message)
            slots[ref]["source_turn_id"] = turn_id
        elif is_rejection(message):
            del slots[ref]

    for entity in (state.get("perception") or {}).get("entities", []):
        name, value = entity.get("name"), entity.get("value")
        if not name or name in NEVER_RECORD or value is None:
            continue
        if entity.get("source_turn_id") != turn_id:
            continue
        quote = entity.get("source_text") or ""
        if name in PRODUCT_NAMING:
            slots[PRODUCT_SLOT] = _slot(
                "product", SESSION_SCOPE, value,
                "confirmed" if _is_decision(quote) else "stated", quote, turn_id)
            continue
        ref = _slot_ref(name, _current_product(slots))
        if ref is None:
            continue
        previous = slots.get(ref)
        if previous is not None and previous["value"] == value:
            continue
        scope, _, slot_name = ref.rpartition("/")
        slots[ref] = _slot(
            slot_name, scope, value,
            "confirmed" if _is_decision(quote) else "stated", quote, turn_id)

    patch: dict[str, Any] = {}
    if slots != (state.get("working_slots") or {}):
        patch["working_slots"] = slots
    confirmed = {ref: value for ref, value in (state.get("confirmed_slots") or {}).items()
                 if "/" not in ref}
    confirmed.update({ref: {"value": slot["value"], "source_turn_id": slot["source_turn_id"]}
                      for ref, slot in slots.items() if slot["status"] == "confirmed"})
    cart = cart_from_slots(slots)
    if cart != (state.get("cart") or []):
        patch["cart"] = cart
    if confirmed != (state.get("confirmed_slots") or {}):
        patch["confirmed_slots"] = confirmed
    return patch


def _slot(name: str, scope: str, value: Any, status: str, quote: str, turn_id: str) -> dict:
    return {"name": name, "scope": scope, "value": value, "status": status,
            "evidence": [quote.strip()[:MAX_EVIDENCE_CHARS]] if quote.strip() else [],
            "source_turn_id": turn_id}


DEFAULT_QTY = 1


def cart_from_slots(slots: dict) -> list[dict]:
    """The line the customer has actually chosen, or nothing."""
    product = slots.get(PRODUCT_SLOT)
    if product is None or product["status"] != "confirmed" or not product.get("value"):
        return []
    sku = str(product["value"])
    qty = slots.get(f"product:{sku}/qty", {}).get("value")
    return [{"line_id": f"line-{sku}", "sku": sku,
             "qty": int(qty) if isinstance(qty, int) and qty > 0 else DEFAULT_QTY}]


QUOTE_TOOL = "pricing_get_quote"


def capture_quote(state: dict) -> dict:
    """Snapshot a price the pricing tool actually returned, or change nothing."""
    captured: dict[str, Any] = {}
    ids: list[str] = []
    quoted_on: str | None = None
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        if outcome.get("name") != QUOTE_TOOL:
            continue
        payload = outcome.get("payload") or {}
        data = payload.get("data")
        if not payload.get("ok") or not isinstance(data, dict):
            continue
        sku, price = data.get("sku"), data.get("final_price_vnd")
        if not isinstance(sku, str) or not isinstance(price, int) or isinstance(price, bool):
            continue
        args = (outcome.get("trace") or {}).get("args") or {}
        on = args.get("on")
        if not isinstance(on, str) or not on:
            continue
        captured[sku] = price
        quoted_on = on
        if outcome.get("id"):
            ids.append(str(outcome["id"]))
    if not captured:
        return {}
    cart = list(state.get("cart") or [])
    previous = state.get("quote_snapshot") or {}
    snapshot = {
        "cart_snapshot": cart,
        "quotes": [{"sku": sku, "final_price_vnd": price}
                   for sku, price in sorted(captured.items())],
        "quoted_on": quoted_on,
        "source_tool_call_ids": sorted(set(ids)),
        "revision": previous.get("revision", 0) + 1,
    }
    if {key: snapshot[key] for key in snapshot if key != "revision"} == \
            {key: previous.get(key) for key in snapshot if key != "revision"}:
        return {}
    return {"quote_snapshot": snapshot}


def quote_status(state: dict) -> tuple[str, str | None]:
    """Whether the stored quote is still a price the agent may state."""
    snapshot = state.get("quote_snapshot")
    if not snapshot:
        return "none", None
    if snapshot.get("quoted_on") != state.get("call_date"):
        return "stale", "quoted_on_another_business_date"
    if (snapshot.get("cart_snapshot") or []) != (state.get("cart") or []):
        return "stale", "cart_changed"
    return "valid", None


def _display(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return value[:MAX_VALUE_CHARS] + "…"
    return value


def working_projection(state: dict) -> dict:
    """What the model may see of working memory."""
    slots = state.get("working_slots") or {}
    product = _current_product(slots)
    confirmed: dict[str, Any] = {}
    stated: dict[str, Any] = {}
    pending: list[dict[str, Any]] = []
    for ref in sorted(slots):
        slot = slots[ref]
        if slot["name"] in NEVER_RECORD or ref == PRODUCT_SLOT:
            continue
        if slot["scope"].startswith("product:") and slot["scope"] != f"product:{product}":
            continue
        if slot["status"] == "confirmed":
            confirmed[slot["name"]] = _display(slot["value"])
        elif slot["status"] == "pending":
            pending.append({"slot_ref": ref, "proposed_value": _display(slot["value"])})
        else:
            stated[slot["name"]] = _display(slot["value"])
    projection = {
        "current_product": product,
        "confirmed": dict(list(confirmed.items())[:MAX_PROJECTED]),
        "stated": dict(list(stated.items())[:MAX_PROJECTED]),
        "pending_confirmation": pending[:MAX_PROJECTED],
        "must_not_ask_open": sorted({*confirmed, *stated})[:MAX_PROJECTED],
        "cart": [{"sku": line["sku"], "qty": line["qty"]}
                 for line in (state.get("cart") or [])[:MAX_PROJECTED]],
        "quote": _quote_projection(state),
    }
    unscoped = _unscoped_names(state, product)
    if unscoped:
        projection["needs_product_before_recording"] = unscoped[:MAX_PROJECTED]
    return projection


def _quote_projection(state: dict) -> dict:
    """What the agent may say about price right now."""
    status, reason = quote_status(state)
    if status != "valid":
        projection = {"status": status}
        if reason:
            projection["reason"] = reason
            projection["needs"] = "pricing.get_quote"
        return projection
    snapshot = state["quote_snapshot"]
    return {
        "status": "valid", "quoted_on": snapshot["quoted_on"],
        "prices": {quote["sku"]: quote["final_price_vnd"]
                   for quote in snapshot.get("quotes", [])[:MAX_PROJECTED]},
    }


def _unscoped_names(state: dict, product: str | None) -> list[str]:
    """Product-scoped names this turn supplied with no product to attach them to."""
    if product:
        return []
    turn_id = state.get("turn_id")
    return sorted({
        entity["name"] for entity in (state.get("perception") or {}).get("entities", [])
        if entity.get("name") in PRODUCT_SCOPED
        and entity.get("source_turn_id") == turn_id and entity.get("value") is not None})
