"""Working memory: what this session has heard, and how sure it is of each piece."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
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
#: Words that make a mention a choice. The ordering phrases are here because a customer
#: who says "len don cho chi di" has decided as plainly as one who says "lay cai do" --
#: and without them that turn produced no cart line, so the order being asked for could
#: not be placed at all.
_DIRECTIVE = re.compile(
    r"\b(?:doi sang|doi qua|doi thanh|lay|chon|chot|dat)\b"
    r"|\b(?:len|lam|chot|tao)\s+don\b|\bdat\s+(?:hang|mua)\b")
_AFFIRM_MAX_CHARS = 48


_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def normalise(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace. Matching only, never storage."""
    folded = unicodedata.normalize("NFD", (text or "").translate(_DSTROKE))
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


_ROOM_NAME = re.compile(r"\b(?:phong (?:khach|ngu|lam viec|an|hoc|sinh hoat)|nha bep|gian bep)\b")
_AREA_UNIT = re.compile(r"(?<![a-z])(?:m2|m²|met vuong)\b")


def room_area_matches_topic(state: dict) -> bool:
    """A saved area can be reused only for the same explicitly named room."""
    rooms: set[str] = set()
    for message in reversed(state.get("messages") or []):
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        words = normalise(message.additional_kwargs.get("canonical") or message.content)
        named = set(_ROOM_NAME.findall(words))
        if _AREA_UNIT.search(words):
            return not rooms or (len(rooms) == 1 and named == rooms)
        if not rooms and named:
            rooms = named
    return not rooms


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


_DECISION_NEGATION = re.compile(
    r"\b(?:khong|ko|chua|dung|thoi|khoi|khong phai)\s+(?:\w+\s+){0,2}"
    r"(?:doi sang|doi qua|doi thanh|lay|chon|chot|dat|len don|lam don|tao don|dat hang|dat mua)\b")


def _positive_decision(text: str) -> bool:
    """True when ``text`` contains an unnegated buying/selection directive."""
    flat = normalise(text)
    if not _DIRECTIVE.search(flat) or _DECISION_NEGATION.search(flat):
        return False
    return not is_rejection(text)


def _is_decision(source_text: str) -> bool:
    """Was the value named as a choice? Evidence is the entity's own quote."""
    return bool(_DIRECTIVE.search(normalise(source_text)))


_CLAUSE_SPLIT = re.compile(r"[,.;!?\n]|\bnhung\b")


def _decision_in_clause(message: str, quote: str) -> bool:
    """Does the clause of ``message`` that holds ``quote`` carry a decision word?

    The rules extractor quotes only the product span ("may loc khong khi AirPure X"), where
    the model's reading quotes the whole clause ("lay may loc ..."). The decision word is in
    the clause either way, so it is looked for there: a word in another clause ("xem AirPure
    X, chua lay dau") does not count.
    """
    flat_message, flat_quote = normalise(message), normalise(quote)
    if not flat_quote or flat_quote not in flat_message:
        return False
    position = flat_message.index(flat_quote)
    start = 0
    for found in _CLAUSE_SPLIT.finditer(flat_message):
        if found.end() <= position:
            start = found.end()
        elif found.start() >= position + len(flat_quote):
            return _is_decision(flat_message[start:found.start()])
        else:                       # a separator inside the quote itself
            break
    return _is_decision(flat_message[start:])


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


#: Export keys under which a recalled product may be found, most specific first.
_REMEMBERED_PRODUCT_KEYS = ("product_advised", "sku")


def _remembered_product(state: Mapping) -> str | None:
    """The product this caller was last advised on, when this call has not named one.

    Product-scoped slots need a product, and on a call-back the customer refers to it
    rather than naming it: "đôi sneaker hôm trước". Without this, ``_slot_ref`` returns
    None, the slot is dropped silently, and a stated change of mind can never reach the
    confirmation that would let it supersede a confirmed fact.

    Read from ``retrieval_context`` and not from ``call_brief``: the brief is shed to fit
    a token budget, so taking the product from there would make capture depend on how
    long the call had been -- the same bug, reappearing only under pressure.

    Private data, so it carries the same two checks the brief applies: identity must be
    resolved, and the fact must belong to this caller and still be active.
    """
    identity = state.get("identity") or {}
    customer_ref = identity.get("customer_ref")
    if identity.get("status") != "resolved" or not customer_ref:
        return None
    data = ((state.get("retrieval_context") or {}).get("profile") or {}).get("data") or {}
    for key in _REMEMBERED_PRODUCT_KEYS:
        record = data.get(key)
        if isinstance(record, Mapping):
            if record.get("customer_ref") not in (None, customer_ref):
                continue
            if record.get("lifecycle_status") not in (None, "active"):
                continue
            value = record.get("value")
        else:
            value = record
        if isinstance(value, str) and value.strip():
            return value
    return None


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


def _chosen_attributes(slots: dict) -> dict[str, object]:
    """The size and colour this session has settled on, whatever product they hang off.

    Read across scopes rather than from one product's prefix: the slot scope is keyed by
    the name the customer used, and the same session can refer to a product more than
    one way. A confirmed value wins over a merely stated one.
    """
    chosen: dict[str, object] = {}
    for name in ("size", "color", "variant_sku"):
        candidates = [slot for ref, slot in slots.items()
                      if slot.get("name") == name and slot.get("value") is not None]
        if not candidates:
            continue
        preferred = next((slot for slot in candidates if slot.get("status") == "confirmed"),
                         candidates[-1])
        chosen[name] = preferred["value"]
    return chosen


def resolve_variant(sku: str, slots: dict, items: list[dict]) -> str | None:
    """The variant the customer actually chose, for a product that has variants.

    An order for a product with variants is placed on a variant: BTC expects
    the size/colour variant SKU, not its parent SKU. The cart used to hold the
    parent, so the submitted variant line never matched the quoted basket.

    ``None`` when the attributes do not pin exactly one. Two candidate variants is a
    question for the customer, not a coin toss, and a parent SKU standing in for a
    variant would be an order for something nobody chose.
    """
    item = next((entry for entry in items
                 if isinstance(entry.get("sku"), str) and entry["sku"] == sku), None)
    if item is None:
        # No row for this sku, which means it is not a parent we know of -- a variant
        # sku, or a product nothing has listed. Either way there is nothing to narrow.
        # This is only safe because the rows persist: when they did not, a parent whose
        # listing had aged out of the turn looked exactly like a variant and was ordered
        # as one.
        return sku
    variants = [variant for variant in item.get("variants") or []
                if isinstance(variant, dict) and isinstance(variant.get("variant_sku"), str)]
    if not variants:
        return sku
    chosen = _chosen_attributes(slots)
    named = chosen.get("variant_sku")
    if isinstance(named, str):
        exact = [v for v in variants if v["variant_sku"] == named]
        if len(exact) == 1:
            return exact[0]["variant_sku"]
    matching = variants
    for field in ("size", "color"):
        wanted = chosen.get(field)
        if wanted is None:
            continue
        matching = [v for v in matching
                    if normalise(str(v.get(field))) == normalise(str(wanted))]
    return matching[0]["variant_sku"] if len(matching) == 1 else None


def _quoted_product(state: dict) -> str | None:
    """The single product this call has a live quote for, if there is exactly one.

    The last link in the chain, and the one that unblocks a customer who commits
    without naming anything: "Ung em len don cho chi di" after the agent has priced one
    machine. The product slot may hold an ambiguous phrase ("may loc khong khi") and
    the brief may carry no advised product, but a valid quote names a canonical SKU a
    pricing tool returned for this call -- the agent priced it and the customer
    accepted it.

    Only when the quote is for one SKU. Two priced products and it is no longer obvious
    which was meant, which is a question rather than an assumption. The order guard
    still checks price and quantity against that quote afterwards, so this decides what
    is being ordered, never on what terms.
    """
    snapshot = state.get("quote_snapshot") or {}
    if not snapshot or snapshot.get("quoted_on") != state.get("call_date"):
        return None
    skus = {unit.get("sku") for unit in (snapshot.get("quotes") or [])
            if isinstance(unit, dict) and isinstance(unit.get("sku"), str)}
    return next(iter(skus)) if len(skus) == 1 else None


def _apply_entities(slots: dict, entities: list[dict], turn_id: str, message: str,
                    state: Mapping) -> None:
    """Record this turn's entities in ``slots`` (in place)."""
    turn_products = {
        normalise(str(e.get("value")))
        for e in entities
        if e.get("name") in PRODUCT_NAMING and e.get("source_turn_id") == turn_id
        and isinstance(e.get("value"), str) and e.get("value").strip()
    }
    single_turn_decision = len(turn_products) == 1 and _positive_decision(message)
    for entity in entities:
        name, value = entity.get("name"), entity.get("value")
        if not name or name in NEVER_RECORD or value is None:
            continue
        if entity.get("source_turn_id") != turn_id:
            continue
        if name == "qty" and entity.get("polarity") == "retract":
            continue
        quote = entity.get("source_text") or ""
        if name in PRODUCT_NAMING:
            chosen = (_is_decision(quote) or _decision_in_clause(message, quote)
                      or single_turn_decision)
            slots[PRODUCT_SLOT] = _slot(
                "product", SESSION_SCOPE, value,
                "confirmed" if chosen else "stated", quote, turn_id)
            continue
        # Memory is the fallback, never an override: a product named in this session
        # wins, because the live call is the truth and the recall may be days old.
        ref = _slot_ref(name, _current_product(slots) or _remembered_product(state))
        if ref is None:
            continue
        previous = slots.get(ref)
        if previous is not None and previous["value"] == value:
            continue
        scope, _, slot_name = ref.rpartition("/")
        slots[ref] = _slot(
            slot_name, scope, value,
            "confirmed" if _is_decision(quote) else "stated", quote, turn_id)


def slots_with_extraction(state: Mapping, entities: list[dict]) -> dict:
    """The working_slots patch that adds the model's reading of a finished turn.

    The rules read the turn before the reply; the model's extraction lands after it. What
    the model understood (a small child at home -> has_children) is added to working memory
    here, so the rest of the call reasons from it, not from the rules alone. Only the
    entity step of ``observe_slots``: confirmation handling already ran for this turn.
    """
    slots = {ref: dict(slot) for ref, slot in (state.get("working_slots") or {}).items()}
    _apply_entities(slots, entities, state.get("turn_id") or "", _current_message(state), state)
    return {"working_slots": slots} if slots != (state.get("working_slots") or {}) else {}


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

    _apply_entities(slots, (state.get("perception") or {}).get("entities", []),
                    turn_id, message, state)

    patch: dict[str, Any] = {}
    if slots != (state.get("working_slots") or {}):
        patch["working_slots"] = slots
    confirmed = {ref: value for ref, value in (state.get("confirmed_slots") or {}).items()
                 if "/" not in ref}
    confirmed.update({ref: {"value": slot["value"], "source_turn_id": slot["source_turn_id"]}
                      for ref, slot in slots.items() if slot["status"] == "confirmed"})
    items = catalog_items(state)
    # Carried forward, never replaced: this turn's results add to what the session has
    # already resolved rather than standing in for it.
    index = {**(state.get("resolved_skus") or {}), **resolution_index(items)}
    # Also remember the forms the customer actually used. The catalog supplies full
    # names, and a customer says a shorter one -- "Xiaomi Smart 4 Pro" for "May loc
    # khong khi Xiaomi Smart 4 Pro". Matching the remembered index exactly is
    # deliberate, so the shorthand has to be recorded when it resolves or it stops
    # resolving as soon as the catalog result ages out of the turn.
    spoken_forms = [entity.get("value") for entity in
                    (state.get("perception") or {}).get("entities", [])
                    if entity.get("name") in {"sku", "product_name"}]
    spoken_forms.append(_current_product(slots))
    for spoken in spoken_forms:
        if not isinstance(spoken, str) or not spoken.strip():
            continue
        resolved = resolve_sku(spoken, items, index)
        if resolved is not None:
            index[normalise(spoken)] = resolved
    if index != (state.get("resolved_skus") or {}):
        patch["resolved_skus"] = index
    cart = cart_from_evidence(
        slots, (state.get("perception") or {}).get("entities", []), turn_id,
        state.get("cart") or [], message, catalog=items, index=index,
        scope_product=(_current_product(slots) or _remembered_product(state)
                       or _quoted_product(state)))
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

def cart_from_slots(slots: dict, catalog: list[dict] | None = None,
                    index: dict[str, str] | None = None) -> list[dict]:
    """The line the customer has actually chosen, or nothing.

    The product slot holds the name the customer used, so it is resolved before it can
    become a cart line -- the cart's ``sku`` is an identifier the order guard matches
    against a quote, not a label.
    """
    product = slots.get(PRODUCT_SLOT)
    if product is None or product["status"] != "confirmed" or not product.get("value"):
        return []
    spoken = str(product["value"])
    sku = resolve_sku(spoken, list(catalog or []), index)
    if sku is None:
        return []
    sku = resolve_variant(sku, slots, list(catalog or []))
    if sku is None:
        return []
    qty = slots.get(f"product:{spoken}/qty", {}).get("value")
    return [{"line_id": f"line-{sku}", "sku": sku,
             "qty": int(qty) if isinstance(qty, int) and qty > 0 else DEFAULT_QTY}]


def cart_from_evidence(slots: dict, entities: list[dict], turn_id: str,
                       previous_cart: list[dict] | None = None,
                       message: str = "", catalog: list[dict] | None = None,
                       scope_product: str | None = None,
                       index: dict[str, str] | None = None) -> list[dict]:
    """Preserve a chosen basket until new evidence replaces or extends it.

    ``catalog`` resolves what the customer named to a canonical SKU. Without it a
    candidate cannot become a cart line at all: this field is what the order guard
    compares against the quoted basket, and holding a spoken product name here is what
    made every order look like a basket mismatch. An unresolved or ambiguous product
    leaves no line, which is the honest state -- we do not know what to order.

    ``scope_product`` is the product already under discussion, for a customer who
    commits without naming it again ("em len don cho chi di"). It is used only when the
    turn itself carries a decision, so browsing never fills a basket.
    """
    catalog = list(catalog or [])
    decisions = []
    turn_named = {
        normalise(str(e.get("value")))
        for e in entities
        if e.get("name") in {"sku", "product_name"} and e.get("source_turn_id") == turn_id
        and isinstance(e.get("value"), str) and e.get("value").strip()
    }
    # Cross-clause anaphoric choice ("AirPure Y hợp hơn thì báo giá, anh lấy mẫu đó nhé"):
    # one product named in the turn plus an unnegated buying verb in the same message.
    anaphoric_choice = len(turn_named) == 1 and _positive_decision(message)
    retracted_this_turn = {
        resolve_sku(e.get("value"), catalog, index)
        for e in entities
        if e.get("name") in {"sku", "product_name"}
        and e.get("source_turn_id") == turn_id
        and e.get("polarity") == "retract"
        and isinstance(e.get("value"), str)
    } - {None}
    if retracted_this_turn and previous_cart:
        previous_cart = [line for line in previous_cart if line.get("sku") not in retracted_this_turn]
    for entity in entities:
        if entity.get("name") not in {"sku", "product_name"}:
            continue
        if entity.get("source_turn_id") != turn_id:
            continue
        if entity.get("polarity") == "retract":
            continue
        candidate, quote = entity.get("value"), entity.get("source_text") or ""
        if not isinstance(candidate, str) or not candidate:
            continue
        if not (_is_decision(quote) or _decision_in_clause(message, quote) or anaphoric_choice):
            continue
        resolved = resolve_sku(candidate, catalog, index)
        if resolved is not None:
            resolved = resolve_variant(resolved, slots, catalog)
        if resolved is not None and resolved not in decisions:
            decisions.append(resolved)
    if not decisions and not previous_cart and _is_decision(message):
        # Committing to the product already in hand. Resolved the same way, so a product
        # we cannot identify still produces no line.
        resolved = resolve_sku(scope_product, catalog, index)
        if resolved is not None:
            resolved = resolve_variant(resolved, slots, catalog)
        if resolved is not None:
            decisions.append(resolved)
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
        return cart_from_slots(slots, catalog, index)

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


def catalog_items(state: dict) -> list[dict]:
    """Every catalog item this turn has seen, from traces and tool outcomes alike.

    Both are read because the two carry the same results at different stages of a turn,
    and a resolution that worked only in one of them would depend on where in the loop
    it was asked.
    """
    items: list[dict] = []
    for trace in state.get("tool_calls") or []:
        if trace.get("name") != "catalog.search":
            continue
        result = trace.get("result")
        if isinstance(result, dict) and not result.get("error"):
            items.extend(result.get("items") or [])
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        if outcome.get("name") != "catalog_search":
            continue
        payload = outcome.get("payload") or {}
        data = payload.get("data")
        if payload.get("ok") and isinstance(data, dict):
            items.extend(data.get("items") or [])
    items.extend(_tool_verified_skus(state))
    items.extend(state.get("known_products") or [])
    merged: dict[str, dict] = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("sku"), str):
            continue
        # A richer row wins: a sku echoed by a pricing tool carries no variants, and must
        # not displace the catalog listing that does.
        current = merged.get(item["sku"])
        if current is None or len(item.get("variants") or []) > len(current.get("variants") or []):
            merged[item["sku"]] = item
    return list(merged.values())


def product_rows(items: list[dict]) -> list[dict]:
    """Catalog rows reduced to the fields resolution needs, for keeping across turns."""
    rows = []
    for item in items:
        if not isinstance(item.get("sku"), str):
            continue
        rows.append({
            "sku": item["sku"], "name": item.get("name"),
            "variants": [{"variant_sku": v.get("variant_sku"), "size": v.get("size"),
                          "color": v.get("color")}
                         for v in item.get("variants") or []
                         if isinstance(v, dict) and isinstance(v.get("variant_sku"), str)],
        })
    return rows


#: Commerce tools that answer for a sku by echoing it back on success. A quote or a
#: stock check that names a sku has validated it as surely as a search listing did.
_SKU_AUTHORITIES = {"pricing_get_quote", "pricing_quote_order", "inventory_check",
                    "pricing.get_quote", "pricing.quote_order", "inventory.check"}


def _tool_verified_skus(state: dict) -> list[dict]:
    """Skus a commerce tool has confirmed this turn, as resolution evidence.

    ``catalog.search`` is not the only authority. In the failing run the agent priced
    the product and then took the order instruction, with no search in that call at
    all: the quote had already echoed the SKU back, so the identifier was verified
    even though no listing was in hand. Requiring a search result would leave the cart
    empty for a product the commerce layer had just confirmed.

    Only successful results count, and only the sku a tool itself returned -- never the
    one that was sent to it, which is the unverified candidate we are trying to check.
    """
    found: list[dict] = []
    seen: set[str] = set()

    def take(value: object) -> None:
        if isinstance(value, str) and value and value not in seen:
            seen.add(value)
            found.append({"sku": value})

    for trace in state.get("tool_calls") or []:
        if trace.get("name") not in _SKU_AUTHORITIES:
            continue
        result = trace.get("result")
        if not isinstance(result, dict) or result.get("error"):
            continue
        take(result.get("sku"))
        for unit in result.get("units") or []:
            if isinstance(unit, dict):
                take(unit.get("sku"))
    for outcome in (state.get("orchestration") or {}).get("tool_outcomes", []):
        if outcome.get("name") not in _SKU_AUTHORITIES:
            continue
        payload = outcome.get("payload") or {}
        data = payload.get("data")
        if not payload.get("ok") or not isinstance(data, dict):
            continue
        take(data.get("sku"))
        for unit in data.get("units") or []:
            if isinstance(unit, dict):
                take(unit.get("sku"))
    return found


def resolution_index(items: list[dict]) -> dict[str, str]:
    """Every spoken form these results license, mapped to its canonical SKU.

    Built so the mapping can outlive the turn that earned it: the tool traces it comes
    from are cleared each turn, and a customer who names a product in one turn and
    commits in a later one must still be resolvable.
    """
    index: dict[str, str] = {}
    for item in items:
        sku, name = item.get("sku"), item.get("name")
        if not isinstance(sku, str) or not sku:
            continue
        index[normalise(sku)] = sku
        if isinstance(name, str) and name.strip():
            index[normalise(name)] = sku
        for variant in item.get("variants") or []:
            if isinstance(variant, dict) and isinstance(variant.get("variant_sku"), str):
                index[normalise(variant["variant_sku"])] = variant["variant_sku"]
    return index


def resolve_sku(candidate: object, items: list[dict],
                index: dict[str, str] | None = None) -> str | None:
    """One canonical catalog SKU for what the customer named, or None.

    What perception calls ``sku`` is a *candidate*, not an identifier: it carries
    whatever the customer said -- "Xiaomi 4 Pro", "AirPure X", "may loc khong khi xiao
    mi bon pro". The cart used to store that string in its ``sku`` field, so the order
    guard compared "Xiaomi 4 Pro" against the resolved SKU the agent
    submitted and refused every order as a basket mismatch. A candidate that looks like
    a real SKU is still only a candidate; it is matched against the catalog like any
    other.

    None when nothing matches and None when several do. Guessing between two variants
    is how a customer ends up ordered the wrong thing, and an unresolved product is a
    reason to ask rather than to assume.
    """
    if not isinstance(candidate, str) or not candidate.strip():
        return None
    wanted = normalise(candidate)
    # What an earlier turn already resolved. Exact only: a remembered mapping is a
    # decision already taken, and widening it to suffixes here would let one session's
    # shorthand resolve a different product later in the call.
    if index and wanted in index:
        return index[wanted]
    matches = set()
    for item in items:
        sku, name = item.get("sku"), item.get("name")
        if isinstance(sku, str) and normalise(sku) == wanted:
            matches.add(sku)
        elif isinstance(name, str) and isinstance(sku, str) and (
                normalise(name) == wanted or normalise(name).endswith(" " + wanted)):
            matches.add(sku)
        for variant in item.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_sku = variant.get("variant_sku")
            if isinstance(variant_sku, str) and normalise(variant_sku) == wanted:
                matches.add(variant_sku)
    return next(iter(matches)) if len(matches) == 1 else None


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
    items = catalog_items(state)
    index = {**(state.get("resolved_skus") or {}), **resolution_index(items)}
    cart = []
    for choice in chosen:
        # The same resolver the cart uses, so the two projections cannot disagree about
        # what the customer chose -- which is exactly how one of them ended up holding a
        # product name while the other held a SKU.
        sku = resolve_sku(choice, items, index)
        if sku is None:
            return []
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
    # The cart as it will be once this turn's results are settled, not as it was before
    # them. observe_slots builds the cart at the start of a turn, before any tool has
    # run, so a product whose SKU only became resolvable from this turn's catalog or
    # pricing result is still missing from state["cart"] here. Snapshotting the stale
    # empty cart made the quote read "cart_changed" the moment resolution caught up --
    # the customer had changed nothing.
    items = catalog_items(state)
    index = {**(state.get("resolved_skus") or {}), **resolution_index(items)}
    settled_cart = cart_from_slots(state.get("working_slots") or {}, items, index)
    cart = named_cart or existing_cart or settled_cart
    inferred_cart = False
    if not existing_cart and not settled_cart and name == QUOTE_ORDER_TOOL:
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


def working_projection(state: dict, *, full: bool = True) -> dict:
    """What the model may see of working memory.

    ``full=False`` is the prompt's view while the customer's words are all in the history:
    what they said is not repeated, only what the host holds beyond them -- the cart, a
    value awaiting confirmation, and what must not be asked again.
    """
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
    if not full:
        for key in ("current_product", "confirmed", "stated", "quote"):
            projection.pop(key)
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
