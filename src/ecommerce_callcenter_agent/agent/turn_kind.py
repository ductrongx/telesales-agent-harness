"""What kind of turn this is, read from the customer's own words.

Deterministic code over the customer's words and the session state; it never asks the
model and never shapes the model's reply. Its uses are narrow: detecting an explicit,
unrevoked order request (the consent guard) and the few situational notes the request
builder adds (a host continuation, a customer referring to an earlier call with no
history on record, a private request from an unidentified customer).
"""
from __future__ import annotations

import re
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.handoff_rules import handoff_verdict
from ecommerce_callcenter_agent.agent.working import is_affirmation, is_rejection, normalise

TurnKind = Literal[
    "continuation", "opening_returning", "decision", "acknowledgement", "closing",
    "deferral", "objection", "question", "statement",
]

# -- lexicons (folded, accent-free) ---------------------------------------------------

_ORDER_INTENT = re.compile(
    r"\b(?:len don|chot don|chot luon|chot nhe|chot nha|chot\b|dat hang|dat luon|dat don|"
    r"tao don|order|mua luon|lay luon|lay nhe|lay nha|lay di|lam don|"
    r"xac nhan (?:don|dat|giup|cho|mua)|dong y (?:dat|mua|lay|chot|len don|tong|gia|don|nhe|nha)|"
    r"lay (?:cai|mau|chiec|loai|doi|size|bo|may|hop|goi|ban|sp|san pham)\b|"
    r"(?:ship|gui|giao) (?:cho|ve|toi)\b|dat cho (?:anh|chi|em|minh|toi)\b)")
#: "đừng" and "đúng" both fold to "dung", so the prohibitive is matched on the raw text.
_RAW_PROHIBITIVE = re.compile(r"(?:^|\W)đừng(?:\W|$)", re.IGNORECASE)
_ORDER_NEGATION = re.compile(
    r"\b(?:khong|chua|thoi|huy|hoan)\s+"
    r"(?:(?:muon|can|co|cho|giup|voi|dong y|y|the|nen|duoc|phai)\s+){0,3}"
    r"(?:len don|chot|dat|tao don|lay|mua|ship|gui|giao)\b|\b(?:huy|hoan)\s+don\b|"
    r"\b(?:do not|don t|dont|not yet|never|no need)\b|\bcancel\b|"
    r"\bde (?:sau|khi khac|lan sau)\b|\bchua (?:\w+ ){0,2}(?:quyet|chac|chot)\b")
#: The intent is entertained, not expressed: "xem có lấy không", "nếu lấy thì", "định đặt".
_HYPOTHETICAL = re.compile(
    r"\b(?:xem (?:co|nen)|co nen|neu|gia su|dinh|tinh (?:lay|dat|mua)|hay la|co le|chac la|"
    r"khi nao|bao gio|truoc khi)\b")
_EXCHANGE_INTENT = re.compile(r"\b(?:doi (?:size|sang|qua|mau|cho)|lam thu tuc doi|doi hang)\b")
_CALLBACK_INTENT = re.compile(r"\b(?:goi lai (?:cho|sau|vao|luc)|hen goi|lien he lai)\b")
#: An acknowledgement is made only of these words and contains at least one core word.
_ACK_VOCAB = frozenset({
    "ok", "oke", "okay", "okie", "vang", "da", "u", "uh", "um", "uhm", "duoc", "roi", "hieu",
    "biet", "ro", "nam", "the", "thi", "vay", "a", "ah", "nhe", "nha", "em", "anh", "chi",
    "co", "chu", "bac", "minh", "toi", "cam", "on", "thanks", "la", "hay", "tot", "qua",
    "dung", "chuan", "ne", "nhi", "luon", "ha"})
_ACK_CORE = frozenset({"ok", "oke", "okay", "okie", "vang", "da", "u", "uh", "um", "uhm",
                       "hieu", "biet", "ro", "duoc", "dung", "chuan"})
_CLOSING = re.compile(
    r"\b(?:cam on|thank|tam biet|bye|chao em|the thoi|vay thoi|vay nhe|het roi|"
    r"khong can gi them|khong con gi)\b")
_DEFERRAL = re.compile(
    r"\b(?:de (?:anh|chi|em|minh|toi|co|chu)?\s*(?:hoi|ban|tinh|suy nghi|can nhac|xem|"
    r"trao doi|coi)|hoi (?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa)|"
    r"suy nghi them|can nhac them|tinh sau|xem lai da|goi lai sau|nhan lai sau)\b")
_OBJECTION = re.compile(
    r"\b(?:dat qua|mac qua|cao qua|re hon|ben kia|cho khac|khong dang|dat the|mac the|"
    r"giam (?:them|duoc|gia)|bot (?:duoc|cho|them)|chua tin|so sanh)\b")
#: Question particles whose accents carry the meaning ("à?" asks, "ạ" is politeness), so
#: they are matched on the raw text, never on the folded one.
_RAW_QUESTION_PARTICLE = re.compile(r"(?:^|\s)(?:à|hả|hử|nhỉ|chứ|sao)\s*[?.!]*$", re.IGNORECASE)
_QUESTION_WORD = re.compile(
    r"\b(?:bao nhieu|bao lau|bao gio|khi nao|nao|the nao|nhu nao|gi|ai|o dau|"
    r"khong|chua|hong|ko|k|dung khong|phai khong|duoc khong|co .{1,30} khong)\s*[?.!]*$"
    r"|\b(?:cho (?:anh|chi|em|minh|toi) hoi|hoi (?:chut|xiu|ti)|kiem tra giup|xem giup|"
    r"tu van|bao gia|gia bn|gia bao nhieu)\b")
_RETURNING_CUE = re.compile(
    r"\b(?:hom truoc|lan truoc|hom qua|tuan truoc|thang truoc|goi lai|vua nhan|vua goi|"
    r"da hoi|da nhan|hoi .{0,20} roi|nhu lan truoc|hom bua)\b")
_CONFIRM_PROMPT = re.compile(
    r"\b(?:xac nhan|dong y|len don|chot don|dat hang|tao don|em len don|em dat)\b")


def current_customer_message(state: dict) -> str:
    """This turn's customer words as the rules read them: the canonical form.

    Chat teencode comes expanded ("sp" -> "sản phẩm"), a spoken model name written out. The
    words exactly as written (what a confirmation must quote) stay the message content.
    """
    turn_id = state.get("turn_id")
    for message in reversed(state.get("messages") or []):
        if (isinstance(message, HumanMessage)
                and message.additional_kwargs.get("turn_id") == turn_id
                and isinstance(message.content, str)):
            canonical = message.additional_kwargs.get("canonical")
            return canonical if isinstance(canonical, str) and canonical else message.content
    return ""


def previous_agent_reply(state: dict, before_index: int | None = None) -> str:
    """The last customer-facing agent text before ``before_index`` (default: now)."""
    messages = list(state.get("messages") or [])
    end = len(messages) if before_index is None else before_index
    for message in reversed(messages[:end]):
        if isinstance(message, AIMessage) and not message.tool_calls \
                and isinstance(message.content, str) and message.content.strip():
            return message.content
    return ""


def agent_replies_this_call(state: dict, *, exclude_turn: str | None = None) -> list[str]:
    return [m.content for m in state.get("messages") or []
            if isinstance(m, AIMessage) and not m.tool_calls and isinstance(m.content, str)
            and m.content.strip()
            and (exclude_turn is None or m.additional_kwargs.get("turn_id") != exclude_turn)]


_ASKS = re.compile(r"\b(?:nao|gi|sao|khong|ko|chua|duoc khong|dc k|hong)\s*$")


def has_order_intent(text: str) -> bool:
    """An explicit order request. A question about ordering is not one."""
    if "?" in (text or ""):
        return False
    flat = re.sub(r"[^\w\s]", " ", normalise(text))
    flat = re.sub(r"\s+", " ", flat).strip()
    if _ASKS.search(flat):
        return False
    # A deferral ("để chị bàn với chồng") or a hypothetical ("xem có lấy", "nếu lấy") in the
    # same message means the decision has not been made, whatever product word follows.
    if _DEFERRAL.search(flat) or _HYPOTHETICAL.search(flat) or _RAW_PROHIBITIVE.search(text):
        return False
    return bool(_ORDER_INTENT.search(flat)) and not _ORDER_NEGATION.search(flat)


def revokes_order(text: str) -> bool:
    flat = re.sub(r"[^\w\s]", " ", normalise(text))
    return bool(_ORDER_NEGATION.search(flat) or _RAW_PROHIBITIVE.search(text or "")) \
        or is_rejection(text)


def is_confirmation_prompt(text: str) -> bool:
    """Did the agent ask the customer to confirm an order?"""
    flat = normalise(text)
    return "?" in (text or "") and bool(_CONFIRM_PROMPT.search(flat))


def affirms(text: str) -> bool:
    """A yes, possibly followed by more ("Dạ đúng rồi em. Anh nhận theo lịch đó nhé.").

    The reply opens with an affirmative clause, and no clause of it declines, defers or
    asks a question.
    """
    if "?" in (text or "") or revokes_order(text):
        return False
    flat = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", normalise(text))).strip()
    if _DEFERRAL.search(flat) or _HYPOTHETICAL.search(flat):
        return False
    clauses = [c for c in re.split(r"[.,;!\n]+", text or "") if c.strip()]
    return bool(clauses) and (is_affirmation(clauses[0]) or (
        len(clauses) > 1 and normalise(clauses[0]) in {"da", "vang", "u", "ok"}
        and is_affirmation(clauses[1])))


def consents_to_order(text: str, previous_agent: str) -> bool:
    """An explicit order request, or a yes to the agent's own confirmation question."""
    if has_order_intent(text):
        return True
    return is_confirmation_prompt(previous_agent) and affirms(text)


def is_first_turn_of_call(state: dict) -> bool:
    turn_id = state.get("turn_id")
    return not any(isinstance(m, AIMessage) and m.additional_kwargs.get("turn_id") != turn_id
                   for m in state.get("messages") or [])


def is_returning(state: dict, text: str) -> bool:
    brief = state.get("call_brief") or {}
    return bool(brief.get("is_returning")) or bool(_RETURNING_CUE.search(normalise(text)))


def _from_reading(state: dict, text: str, reading: dict) -> dict[str, Any]:
    """The turn kind from the classifier's reading of what the customer meant.

    Only an acknowledgement is still recognised by its words: a closed vocabulary of a few
    short tokens ("ok", "dạ vâng", "được rồi") is structure, not meaning.
    """
    from ecommerce_callcenter_agent.perception.intent import YES

    flat = normalise(text)
    ack_words = re.sub(r"[^\w\s]", " ", flat).split()
    acknowledged = (bool(ack_words) and len(ack_words) <= 8
                    and all(word in _ACK_VOCAB for word in ack_words)
                    and any(word in _ACK_CORE for word in ack_words))
    order_intent = reading["acts_now"] >= YES
    returning = bool((state.get("call_brief") or {}).get("is_returning")) \
        or reading["returning"] >= YES
    kind: TurnKind
    if is_first_turn_of_call(state) and returning:
        kind = "opening_returning"
    elif order_intent:
        kind = "decision"
    elif reading["deferral"]:
        kind = "deferral"
    elif reading["objection"]:
        kind = "objection"
    elif reading["asks"] >= 0.5:
        kind = "question"
    elif acknowledged:
        kind = "acknowledgement"
    elif reading["closing"] >= YES:
        kind = "closing"
    else:
        kind = "statement"
    return {"kind": kind, "order_intent": order_intent, "returning": returning,
            "callback_intent": reading["deferral"] is not None,
            "handoff": handoff_verdict(state)}


def classify_turn(state: dict, *, continuation: bool = False) -> dict[str, Any]:
    """Turn kind plus the signals it was computed from."""
    if continuation:
        return {"kind": "continuation", "order_intent": False, "returning": False,
                "handoff": handoff_verdict(state, continuation=True)}
    text = current_customer_message(state)
    from ecommerce_callcenter_agent.perception.intent import reading_for_turn

    reading = reading_for_turn(state)
    if reading is not None:
        return _from_reading(state, text, reading)
    flat = normalise(text)
    words = re.sub(r"[^\w\s?]", " ", flat).split()
    previous = previous_agent_reply(state)
    asked = ("?" in text or bool(_QUESTION_WORD.search(re.sub(r"[^\w\s?]", " ", flat)))
             or bool(_RAW_QUESTION_PARTICLE.search(text.strip())))
    ack_words = re.sub(r"[^\w\s]", " ", flat).split()
    acknowledged = (bool(ack_words) and len(ack_words) <= 8
                    and all(word in _ACK_VOCAB for word in ack_words)
                    and any(word in _ACK_CORE for word in ack_words))
    order_intent = consents_to_order(text, previous)
    returning = is_returning(state, text)
    kind: TurnKind
    if is_first_turn_of_call(state) and returning:
        kind = "opening_returning"
    elif order_intent or (_EXCHANGE_INTENT.search(flat) and not asked):
        kind = "decision"
    elif _DEFERRAL.search(flat):
        kind = "deferral"
    elif _OBJECTION.search(flat):
        kind = "objection"
    elif asked:
        kind = "question"
    elif acknowledged:
        kind = "acknowledgement"
    elif _CLOSING.search(flat) and len(words) <= 12:
        kind = "closing"
    else:
        kind = "statement"
    return {"kind": kind, "order_intent": order_intent, "returning": returning,
            "callback_intent": bool(_CALLBACK_INTENT.search(flat)),
            "handoff": handoff_verdict(state)}


# -- sentences ------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")


def sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(text or "") if part and part.strip()]
