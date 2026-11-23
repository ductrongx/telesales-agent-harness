"""What kind of turn this is: the classifier's reading of the customer's words, plus state.

What the customer means (order now, defer, object, ask, close, a returning contact) is read
once per turn by ``perception.intent`` and arrives here as a reading; this module turns it into
a turn kind and the few situational signals the request builder uses (a host continuation, a
returning customer with no history on record, a private request from an unidentified customer).
A turn with no reading -- the classifier is unavailable -- is a neutral ``statement``: nothing
acts on a meaning that was not read. Only structure is read from the words themselves: a short
closed vocabulary of acknowledgements ("ok", "dạ vâng"), and what the Call Brief holds.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage

from ecommerce_callcenter_agent.agent.handoff_rules import handoff_verdict
from ecommerce_callcenter_agent.agent.working import normalise

TurnKind = Literal[
    "continuation", "opening_returning", "decision", "acknowledgement", "closing",
    "deferral", "objection", "question", "statement",
]

# -- acknowledgements (a closed vocabulary, folded and accent-free) --------------------

#: An acknowledgement is made only of these words and contains at least one core word.
_ACK_VOCAB = frozenset({
    "ok", "oke", "okay", "okie", "vang", "da", "u", "uh", "um", "uhm", "duoc", "roi", "hieu",
    "biet", "ro", "nam", "the", "thi", "vay", "a", "ah", "nhe", "nha", "em", "anh", "chi",
    "co", "chu", "bac", "minh", "toi", "cam", "on", "thanks", "la", "hay", "tot", "qua",
    "dung", "chuan", "ne", "nhi", "luon", "ha"})
_ACK_CORE = frozenset({"ok", "oke", "okay", "okie", "vang", "da", "u", "uh", "um", "uhm",
                       "hieu", "biet", "ro", "duoc", "dung", "chuan"})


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


def is_first_turn_of_call(state: dict) -> bool:
    turn_id = state.get("turn_id")
    return not any(isinstance(m, AIMessage) and m.additional_kwargs.get("turn_id") != turn_id
                   for m in state.get("messages") or [])


def _from_reading(state: dict, text: str, reading: dict) -> dict[str, Any]:
    """The turn kind from the classifier's reading of what the customer meant.

    Only an acknowledgement is still recognised by its words: a closed vocabulary of a few
    short tokens ("ok", "dạ vâng", "được rồi") is structure, not meaning.
    """
    from ecommerce_callcenter_agent.perception.intent import YES

    acknowledged = _acknowledged(text)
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


def _acknowledged(text: str) -> bool:
    ack_words = re.sub(r"[^\w\s]", " ", normalise(text)).split()
    return (bool(ack_words) and len(ack_words) <= 8
            and all(word in _ACK_VOCAB for word in ack_words)
            and any(word in _ACK_CORE for word in ack_words))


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
    # Not read: nothing is acted on. Structure still tells a returning customer's opening
    # and a bare acknowledgement.
    returning = bool((state.get("call_brief") or {}).get("is_returning"))
    if is_first_turn_of_call(state) and returning:
        kind: TurnKind = "opening_returning"
    elif _acknowledged(text):
        kind = "acknowledgement"
    else:
        kind = "statement"
    return {"kind": kind, "order_intent": False, "returning": returning,
            "callback_intent": False, "handoff": handoff_verdict(state)}


# -- sentences ------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")


def sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(text or "") if part and part.strip()]
