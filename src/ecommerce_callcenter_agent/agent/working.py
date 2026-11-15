"""Working memory: what this session has heard, and how sure it is of each piece."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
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


#: Sentence-final particles of a Vietnamese yes/no question ("có giảm không", "còn hàng ko
#: shop"), optionally followed by an address word. Spoken and chat turns rarely carry "?".
_FINAL_QUESTION = re.compile(
    r"\b(?:khong|ko|k|hong|hok|chua)\s*(?:shop|em|e|chi|anh|a|ah|ha|nhi|vay|v|ban|nha|ak)?\s*[?.!]*$")
_NEGATION_FIRST = re.compile(r"^(?:khong|ko|k|chua|thoi|hong|hok)\b")


def is_yes_no_question(text: str) -> bool:
    """A question asked without a question mark: content, then a final question particle.

    "Ko em" or "thôi không" is an answer (nothing is asked before the particle);
    "có giảm không" / "dang co giam gi ko shop" asks something.
    """
    flat = re.sub(r"[^\w\s?]", " ", normalise(text))
    flat = re.sub(r"\s+", " ", flat).strip()
    match = _FINAL_QUESTION.search(flat)
    if not match or _NEGATION_FIRST.search(flat):
        return False
    return len(flat[:match.start()].split()) >= 2


def is_rejection(text: str) -> bool:
    """Did this turn answer no? Also short, and also not a question."""
    flat = normalise(text)
    if not flat or len(flat) > _AFFIRM_MAX_CHARS:
        return False
    if flat.endswith("?") or _ASKING.search(flat) or is_yes_no_question(text):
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
    cart = cart_from_evidence(
        slots, (state.get("perception") or {}).get("entities", []), turn_id,
        state.get("cart") or [], message)
    named_choices = {
        normalise(entity["value"])
        for entity in (state.get("perception") or {}).get("entities", [])
        if entity.get("name") == "product_name"
        and entity.get("source_turn_id") == turn_id
        and isinstance(entity.get("value"), str)
        and _is_decision(entity.get("source_text") or "")
    }
    previous_names = set((state.get("quote_snapshot") or {}).get("product_names") or [])
    if named_choices and named_choices != previous_names:
        patch["quote_snapshot"] = None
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


def cart_from_evidence(slots: dict, entities: list[dict], turn_id: str,
                       previous_cart: list[dict] | None = None,
                       message: str = "") -> list[dict]:
    """Preserve a chosen basket until new evidence replaces or extends it."""
    decisions = []
    for entity in entities:
        if entity.get("name") != "sku" or entity.get("source_turn_id") != turn_id:
            continue
        sku, quote = entity.get("value"), entity.get("source_text") or ""
        if isinstance(sku, str) and sku and _is_decision(quote) and sku not in decisions:
            decisions.append(sku)
    previous_cart = list(previous_cart or [])
    if not decisions:
        quantity = next((entity.get("value") for entity in entities
                         if entity.get("name") == "qty"
                         and entity.get("source_turn_id") == turn_id
                         and isinstance(entity.get("value"), int)
                         and not isinstance(entity.get("value"), bool)
                         and entity.get("value") > 0), None)
        if previous_cart and quantity is not None:
            product = _current_product(slots)
            if not product and len(previous_cart) == 1:
                product = previous_cart[0]["sku"]
            updated = [dict(line) for line in previous_cart]
            line = next((item for item in updated if item["sku"] == product), None)
            if line is not None:
                line["qty"] = quantity
                return updated
        if previous_cart:
            return [] if is_rejection(message) else previous_cart
        return cart_from_slots(slots)

    def line_for(sku: str) -> dict:
        qty = slots.get(f"product:{sku}/qty", {}).get("value")
        return {"line_id": f"line-{sku}", "sku": sku,
                "qty": qty if isinstance(qty, int) and not isinstance(qty, bool) and qty > 0
                else DEFAULT_QTY}

    if len(decisions) == 1 and previous_cart:
        flat = normalise(message)
        if re.search(r"\b(?:them|mua them|lay them|bo sung|va ca)\b", flat):
            updated = [dict(line) for line in previous_cart]
            for sku in decisions:
                addition = line_for(sku)
                existing = next((line for line in updated if line["sku"] == sku), None)
                if existing:
                    existing["qty"] += addition["qty"]
                else:
                    updated.append(addition)
            return updated
    return [line_for(sku) for sku in decisions]


QUOTE_TOOL = "pricing_get_quote"
QUOTE_ORDER_TOOL = "pricing_quote_order"


def _named_choice_cart(state: dict) -> list[dict]:
    """Resolve a spoken product name through one unambiguous whole-name catalog match."""
    turn_id = state.get("turn_id")
    chosen = []
    for entity in (state.get("perception") or {}).get("entities", []):
        if (entity.get("name") == "product_name"
                and entity.get("source_turn_id") == turn_id
                and isinstance(entity.get("value"), str)):
            name = entity["value"]
            if name not in chosen:
                chosen.append(name)
    if not chosen:
        return []
    catalog_items = []
    for trace in state.get("tool_calls") or []:
        if trace.get("name") != "catalog.search":
            continue
        result = trace.get("result")
        if isinstance(result, dict) and not result.get("error"):
            catalog_items.extend(result.get("items") or [])
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        if outcome.get("name") != "catalog_search":
            continue
        payload = outcome.get("payload") or {}
        data = payload.get("data")
        if payload.get("ok") and isinstance(data, dict):
            catalog_items.extend(data.get("items") or [])
    cart = []
    for choice in chosen:
        wanted = normalise(choice)
        matches = {item["sku"] for item in catalog_items if isinstance(item, dict)
                   and isinstance(item.get("name"), str)
                   and isinstance(item.get("sku"), str)
                   and (normalise(item["name"]) == wanted
                        or normalise(item["name"]).endswith(" " + wanted))}
        if len(matches) != 1:
            return []
        sku = next(iter(matches))
        quantity = DEFAULT_QTY
        for entity in (state.get("perception") or {}).get("entities", []):
            evidence = normalise(entity.get("source_text") or "")
            if (entity.get("name") == "qty" and entity.get("source_turn_id") == turn_id
                    and normalise(choice) in evidence and isinstance(entity.get("value"), int)
                    and not isinstance(entity.get("value"), bool) and entity["value"] > 0):
                quantity = entity["value"]
                break
        cart.append({"line_id": f"line-{sku}", "sku": sku, "qty": quantity})
    return cart


def capture_quote(state: dict) -> dict:
    """Snapshot the latest quote against its catalog-resolved offer or existing cart."""
    turn_id = state.get("turn_id")
    named_request = any(entity.get("name") == "product_name"
                        and entity.get("source_turn_id") == turn_id
                        for entity in (state.get("perception") or {}).get("entities", []))
    named_cart = _named_choice_cart(state)
    outcomes = (state.get("orchestration") or {}).get("tool_outcomes", [])
    outcome = next((item for item in reversed(outcomes)
                    if item.get("name") in {QUOTE_TOOL, QUOTE_ORDER_TOOL}), None)
    if outcome is None:
        return {"quote_snapshot": None} if named_request else {}
    name = outcome.get("name")
    payload = outcome.get("payload") or {}
    data = payload.get("data")
    if not payload.get("ok") or not isinstance(data, dict):
        return {"quote_snapshot": None} if named_request else {}
    args = (outcome.get("trace") or {}).get("args") or {}
    on = args.get("on")
    if not isinstance(on, str) or not on:
        return {"quote_snapshot": None} if named_request else {}
    existing_cart = list(state.get("cart") or [])
    cart = named_cart or existing_cart
    inferred_cart = False
    if not existing_cart and name == QUOTE_ORDER_TOOL:
        # The executed quote is authoritative evidence of the basket when perception
        # has not yet materialised one. Do not infer or repair malformed tool arguments.
        lines = args.get("lines")
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        resolver = default_resolver()
        if not isinstance(lines, list) or not lines:
            return {"quote_snapshot": None} if named_request else {}
        inferred = []
        for line in lines:
            quantity = line.get("qty", 1) if isinstance(line, dict) else None
            if (not isinstance(line, dict) or not isinstance(line.get("sku"), str)
                    or not line["sku"] or resolver.parent_of(line["sku"]) is None
                    or not isinstance(quantity, int) or isinstance(quantity, bool)
                    or quantity < 1):
                return {"quote_snapshot": None} if named_request else {}
            inferred.append({"line_id": f"line-{line['sku']}", "sku": line["sku"],
                             "qty": quantity})
        if named_request and (not named_cart
                              or Counter(line["sku"] for line in inferred)
                              != Counter(line["sku"] for line in named_cart)):
            return {"quote_snapshot": None}
        cart = inferred
        inferred_cart = True
    if named_request and (not named_cart or
                          Counter(line["sku"] for line in cart)
                          != Counter(line["sku"] for line in named_cart)):
        return {"quote_snapshot": None}
    expected_skus: Counter = Counter()
    for line in cart:
        expected_skus[line["sku"]] += line.get("qty", 1)
    captured: list[dict[str, Any]] = []
    if name == QUOTE_ORDER_TOOL:
        units = data.get("units")
        if not isinstance(units, list) or not units:
            return {"quote_snapshot": None} if named_request else {}
        actual_skus: Counter = Counter()
        for index, unit in enumerate(units):
            if (not isinstance(unit, dict) or not isinstance(unit.get("sku"), str)
                    or not isinstance(unit.get("final_price_vnd"), int)
                    or isinstance(unit.get("final_price_vnd"), bool)):
                return {"quote_snapshot": None} if named_request else {}
            actual_skus[unit["sku"]] += 1
            captured.append({"sku": unit["sku"], "unit_index": index,
                             "line": unit.get("line"),
                             "final_price_vnd": unit["final_price_vnd"]})
        if actual_skus != expected_skus:
            return {"quote_snapshot": None} if named_request else {}
    else:
        sku, price = data.get("sku"), data.get("final_price_vnd")
        if (isinstance(sku, str) and len(cart) == 1 and cart[0]["sku"] != sku
                and cart[0].get("qty", 1) == 1):
            from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

            if default_resolver().same_product(cart[0]["sku"], sku):
                # A quote for the chosen size/colour of the product in the cart is a quote
                # for that cart line; the line now names the variant.
                cart = [{"line_id": f"line-{sku}", "sku": sku, "qty": 1}]
                named_cart = cart
                expected_skus = Counter({sku: 1})
        matches = not cart or (len(expected_skus) == 1 and expected_skus.get(sku) == 1)
        if (not isinstance(sku, str) or not matches
                or not isinstance(price, int) or isinstance(price, bool)):
            return {"quote_snapshot": None} if named_request else {}
        captured.append({"sku": sku, "final_price_vnd": price})
    previous = state.get("quote_snapshot") or {}
    snapshot = {
        "cart_snapshot": cart, "quotes": captured, "quoted_on": on,
        "source_tool": name,
        "source_tool_call_ids": [str(outcome["id"])] if outcome.get("id") else [],
        "revision": previous.get("revision", 0) + 1,
    }
    product_names = sorted({
        normalise(entity["value"])
        for entity in (state.get("perception") or {}).get("entities", [])
        if entity.get("name") == "product_name"
        and entity.get("source_turn_id") == state.get("turn_id")
        and isinstance(entity.get("value"), str)
    })
    if not product_names and cart == previous.get("cart_snapshot"):
        product_names = previous.get("product_names") or []
    if product_names:
        snapshot["product_names"] = product_names
    unchanged = {key: snapshot[key] for key in snapshot if key != "revision"} == \
        {key: previous.get(key) for key in snapshot if key != "revision"}
    patch = {}
    if inferred_cart:
        patch["cart"] = cart
    elif named_cart and named_cart != existing_cart:
        patch["cart"] = named_cart
    if not unchanged:
        patch["quote_snapshot"] = snapshot
    return patch


def quote_status(state: dict) -> tuple[str, str | None]:
    """Whether the stored quote is still a price the agent may state."""
    snapshot = state.get("quote_snapshot")
    if not snapshot:
        return "none", None
    if snapshot.get("quoted_on") != state.get("call_date"):
        return "stale", "quoted_on_another_business_date"
    if (snapshot.get("cart_snapshot") or []) != (state.get("cart") or []):
        return "stale", "cart_changed"
    if snapshot.get("source_tool") != QUOTE_ORDER_TOOL and sum(
            int(line.get("qty", 1)) for line in (state.get("cart") or [])) >= 2:
        return "stale", "order_level_quote_required"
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
            cart = state.get("cart") or []
            multi = sum(int(line.get("qty", 1)) for line in cart) >= 2
            projection["needs"] = "pricing.quote_order" if multi else "pricing.get_quote"
        return projection
    snapshot = state["quote_snapshot"]
    prices = snapshot.get("quotes", [])[:MAX_PROJECTED]
    if snapshot.get("source_tool") != QUOTE_ORDER_TOOL:
        prices = {quote["sku"]: quote["final_price_vnd"] for quote in prices}
    projection = {"status": "valid", "quoted_on": snapshot["quoted_on"], "prices": prices}
    if snapshot.get("source_tool") == QUOTE_ORDER_TOOL:
        projection["source_tool"] = QUOTE_ORDER_TOOL
    return projection


def _unscoped_names(state: dict, product: str | None) -> list[str]:
    """Product-scoped names this turn supplied with no product to attach them to."""
    if product:
        return []
    turn_id = state.get("turn_id")
    return sorted({
        entity["name"] for entity in (state.get("perception") or {}).get("entities", [])
        if entity.get("name") in PRODUCT_SCOPED
        and entity.get("source_turn_id") == turn_id and entity.get("value") is not None})
