"""Working memory: what this session has heard, and how sure it is of each piece.

Three statuses, and the distance between them is the whole point of this module:

* ``stated`` — the customer mentioned a value. Enough not to ask again openly, not enough
  to act on.
* ``pending`` — the agent put that value in a question and has not been answered yet.
* ``confirmed`` — the customer answered that question, or named the value as a decision.
  Only this status is permission to act, and only this status reaches ``confirmed_slots``.

**No status comes from a model label.** Perception's own prompt says an entity is not a
confirmation, so a model that wanted to inflate carry-over credit could do it by calling
every mention confirmed. Every promotion here is decided by code against text, and the
fragment that decided it is stored in ``evidence``. A confirmation with no evidence is a
bug, not a default.

Scoping is the other half. ``color`` is not a fact about a person, it is a choice about one
product, so it is keyed ``product:SKU-AP-X/color`` and a different SKU cannot read it.
``room_area_m2`` is about the room the caller lives in, so it is keyed ``session:self/...``
and lasts as long as the session does — which is until the speaker changes, where
``invalidate_private_context`` removes the group wholesale.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

#: Facts about the caller rather than about a product: one value per session.
SESSION_SCOPE = "session:self"

#: Slot names that describe a choice about one product. Without a known product they cannot
#: be recorded at all: a colour belonging to no SKU is the carry-over bug this scoping exists
#: to prevent, and guessing the SKU would reintroduce it under a confident-looking key.
PRODUCT_SCOPED = frozenset({"color", "size", "variant_sku", "qty"})

#: Entity names that route rather than describe. ``sku`` names which product the rest of the
#: turn is about, so it becomes the session's current product instead of a product slot.
PRODUCT_NAMING = frozenset({"sku"})

#: Never recorded as a slot. The identifier refs carry vault tokens, so a slot built from one
#: would put an identifier in front of the model under a business-sounding name;
#: ``speaker_changed`` is a signal to drop context, not a fact to keep.
NEVER_RECORD = frozenset({"phone_ref", "zalo_id_ref", "fb_id_ref", "speaker_changed"})

#: The slot that holds which product the conversation is on.
PRODUCT_SLOT = f"{SESSION_SCOPE}/product"

#: Projection limits. The prompt gets a summary of working memory, not working memory: a
#: session that mentions forty values must not quietly take the context budget with it.
MAX_PROJECTED = 12
MAX_VALUE_CHARS = 80
MAX_EVIDENCE = 3
MAX_EVIDENCE_CHARS = 200

#: A short reply that agrees. Matched against accent-stripped text so "đúng rồi", "dung roi"
#: and "DUNG ROI" are one pattern, which is what Vietnamese typed into a chat box looks like.
_AFFIRM = re.compile(
    r"\b(?:dung roi|dung the|chinh xac|phai roi|dong y|dung|phai|vang|u|um|uh|"
    r"ok|oke|okay|chot)\b")

#: "Không phải" is a negation built out of an affirmation word, so the general rules below
#: see both signals at once and cancel each other. These phrases are decided first.
_NEGATED_AFFIRM = re.compile(r"\bkhong (?:phai|dung|co|can)\b")

#: Anything here cancels an affirmation rather than merely being absent from it. "Đúng rồi
#: nhưng thôi em đổi màu" is not a yes, and treating it as one confirms a value the customer
#: just withdrew.
_NEGATE = re.compile(r"\b(?:khong|ko|chua|sai|thoi|doi|khac|nham)\b")

#: The agent putting a value into a question. Both forms are closed questions -- which is the
#: only form the brief allows for re-verifying something already known.
_ASKING = re.compile(r"\b(?:dung khong|phai khong|dung chu|co phai)\b")

#: The customer naming a value as a decision rather than as information. This is the one
#: promotion path that does not need a preceding agent question, and it is deliberately
#: narrow: a verb of choosing, not any sentence that happens to contain a value.
_DIRECTIVE = re.compile(r"\b(?:doi sang|doi qua|doi thanh|lay|chon|chot|dat)\b")

#: An affirmation is a short turn. Past this length the match is more likely a value inside a
#: longer sentence than an answer to the question just asked.
_AFFIRM_MAX_CHARS = 48


#: NFD decomposes the tone marks but not "đ", which is its own letter rather than a d with a
#: diacritic. Left alone, every pattern written as "dung" or "doi" silently never matches the
#: two most common words this module has to recognise.
_DSTROKE = str.maketrans({"đ": "d", "Đ": "d"})


def normalise(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace. Matching only, never storage."""
    folded = unicodedata.normalize("NFD", (text or "").translate(_DSTROKE))
    stripped = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def is_affirmation(text: str) -> bool:
    """Did this turn answer yes?

    A question is never an answer. "Giá vẫn như hôm trước đúng không?" contains the same
    word as "đúng rồi" and means the opposite thing, so a trailing question mark or an
    asking phrase rules the turn out before the affirmation patterns are consulted.
    """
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


def _mentions(text: str, value: Any) -> bool:
    """Does this text carry the value's surface?

    Numbers are compared as digits because "25" reaches the customer as "phòng 25m²"; strings
    are compared accent-free for the same reason "đen" has to match "bản đen".
    """
    flat = normalise(text)
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return re.search(rf"(?<!\d){re.escape(str(value))}(?!\d)", flat) is not None
    surface = normalise(str(value))
    return bool(surface) and surface in flat


# --------------------------------------------------------------------------- writing

def _slot_ref(name: str, product: str | None) -> str | None:
    """Where this name belongs, or ``None`` when it cannot be placed."""
    if name in PRODUCT_SCOPED:
        return f"product:{product}/{name}" if product else None
    return f"{SESSION_SCOPE}/{name}"


def _current_product(slots: dict) -> str | None:
    slot = slots.get(PRODUCT_SLOT)
    return str(slot["value"]) if slot and slot.get("value") else None


def _previous_agent_question(state: dict) -> str | None:
    """The last thing the agent said before this turn, if it was a closed question.

    Read from ``messages`` rather than recorded when the reply was produced: the reply is
    built by the orchestrator and finalised by respond, and a question asked in a turn that
    then failed must not leave a pending confirmation behind.
    """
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
    """Read this turn and return the ``working_slots``/``confirmed_slots`` patch.

    Order matters. The agent's previous question is resolved first, because an affirmation in
    this turn answers that question and not anything this turn introduced; only then are the
    turn's own entities recorded. Running it twice on the same state yields the same slots, so
    a retried turn produces no second update.
    """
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
        # Exactly one, or a bare "đúng rồi" would confirm every open question at once. With
        # several pending the answer is genuinely ambiguous, and they stay pending: asking
        # once more costs a question, promoting all of them costs the customer's trust.
        ref = awaiting[0]
        if is_affirmation(message):
            slots[ref]["status"] = "confirmed"
            slots[ref]["evidence"] = _with_evidence(slots[ref], message)
            slots[ref]["source_turn_id"] = turn_id
        elif is_rejection(message):
            # The proposed value was wrong, so it is removed rather than downgraded. Leaving
            # it as "stated" would keep it out of the questions the agent may ask and hand the
            # model a value the customer has just denied.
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
            # No product to attach it to. Not recorded anywhere: the projection recomputes
            # these from perception so the agent is told to ask which product, and a slot
            # under a guessed SKU is the exact carry-over error scoping exists to prevent.
            continue
        previous = slots.get(ref)
        if previous is not None and previous["value"] == value:
            # The same value said again is not a new observation, and must not reset a
            # confirmation back to "stated".
            continue
        scope, _, slot_name = ref.rpartition("/")
        slots[ref] = _slot(
            slot_name, scope, value,
            "confirmed" if _is_decision(quote) else "stated", quote, turn_id)

    patch: dict[str, Any] = {}
    if slots != (state.get("working_slots") or {}):
        patch["working_slots"] = slots
    # Working memory owns exactly the scoped refs, the ones carrying a "/". Any other key in
    # ``confirmed_slots`` was put there by a different path and is copied through: deriving the
    # whole group from working memory would quietly delete it.
    confirmed = {ref: value for ref, value in (state.get("confirmed_slots") or {}).items()
                 if "/" not in ref}
    confirmed.update({ref: {"value": slot["value"], "source_turn_id": slot["source_turn_id"]}
                      for ref, slot in slots.items() if slot["status"] == "confirmed"})
    if confirmed != (state.get("confirmed_slots") or {}):
        # Kept in step rather than derived on read: ``confirmed_slots`` is what the memory
        # bridge and the identity reset already act on, and it must mean only what its name
        # says. Everything less certain stays in ``working_slots``.
        patch["confirmed_slots"] = confirmed
    return patch


def _slot(name: str, scope: str, value: Any, status: str, quote: str, turn_id: str) -> dict:
    return {"name": name, "scope": scope, "value": value, "status": status,
            "evidence": [quote.strip()[:MAX_EVIDENCE_CHARS]] if quote.strip() else [],
            "source_turn_id": turn_id}


# --------------------------------------------------------------------------- reading

def _display(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_VALUE_CHARS:
        return value[:MAX_VALUE_CHARS] + "…"
    return value


def working_projection(state: dict) -> dict:
    """What the model may see of working memory.

    Not the state group. Three things are dropped on the way out: identifier-named slots,
    slots belonging to a product the conversation has moved off, and anything past the size
    caps. ``must_not_ask_open`` is the field that serves the brief's first KPI directly --
    confirmed *and* stated both count, because a value the customer has already said is a
    value the agent may only re-verify with a closed question.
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
            # A choice made about the previous SKU. Kept in state in case the customer goes
            # back to it, never shown as though it applied to the product on the table now.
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
    }
    unscoped = _unscoped_names(state, product)
    if unscoped:
        # Named rather than silently dropped: these are values the customer gave for a product
        # the conversation has not pinned down, and the agent needs to ask which one.
        projection["needs_product_before_recording"] = unscoped[:MAX_PROJECTED]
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
