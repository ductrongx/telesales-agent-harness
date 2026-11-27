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
    if is_first_turn_of_call(state) and reading["returning"] >= YES:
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
    kind: TurnKind = "acknowledgement" if _acknowledged(text) else "statement"
    return {"kind": kind, "order_intent": False, "returning": returning,
            "callback_intent": False, "handoff": handoff_verdict(state)}


_GREETING_ONLY = re.compile(
    r"(?:(?:alo|hello|hi|chao|xin chao)(?: (?:em|anh|chi|shop|ad|a|nha|nhe|oi))*"
    r"|(?:em|anh|chi|shop|ad) oi)(?: (?:anh|chi|minh|em) day)?"
    r"|(?:anh|chi|minh|em) day"
)


def opening_greeting(state: dict) -> str | None:
    """A greeting with no request leaves the customer in control of the topic."""
    from ecommerce_callcenter_agent.agent.persona import customer_honorific

    words = re.sub(r"[^\w\s]", " ", normalise(current_customer_message(state)))
    if not _GREETING_ONLY.fullmatch(" ".join(words.split())):
        return None
    earlier_customer_words = any(
        isinstance(m, HumanMessage) and m.additional_kwargs.get("turn_id") != state.get("turn_id")
        and isinstance(m.content, str) and m.content.strip() for m in state.get("messages") or []
    )
    if earlier_customer_words:
        return None
    who = customer_honorific(state) or "mình"
    return f"Dạ, em chào {who}. {who.capitalize()} cần em giúp gì ạ?"


def call_opening_facts(state: dict) -> dict:
    """Project only the facts PB-01 permits sharing before the caller speaks."""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
    from ecommerce_callcenter_agent.agent.persona import customer_honorific
    from ecommerce_callcenter_agent.perception.entity_schema import BLOCKER_LABELS, CODE_SPEECH, OBJECTION_LABELS

    identity = state["identity"]
    who = customer_honorific(state) or "mình"
    if identity["status"] == "ambiguous":
        return {"kind": "shared", "honorific": "mình"}
    brief = state.get("call_brief") or {}
    if identity["status"] != "resolved" or not brief.get("is_returning"):
        return {"kind": "new", "honorific": who}

    customer = next((item.get("customer_data") or {} for item in identity.get("matches") or []
                     if item.get("customer_ref") == identity.get("customer_ref")), {})
    nested = customer.get("customer")
    if isinstance(nested, dict) and nested.get("customer_id") == identity.get("customer_ref"):
        customer = {**nested, **customer}
    if who == "mình" and customer.get("honorific") in {"anh", "chị", "cô", "chú", "bác", "em"}:
        who = customer["honorific"]
    name = customer.get("name") or customer.get("customer_name")
    facts = {"kind": "returning", "honorific": who}
    if isinstance(name, str) and re.fullmatch(r"\[\[NAME_\d+\]\]", name):
        facts["name"] = name

    anchor = brief.get("continuity_anchor") or {}
    product = default_resolver().product(anchor.get("product")) or {}
    if product.get("name"):
        facts.update(product=product["name"], product_sku=product["sku"])
    labels = {**BLOCKER_LABELS, **OBJECTION_LABELS}
    for value in anchor.get("concern") or []:
        folded = normalise(value) if isinstance(value, str) else ""
        code = next((code for code, label in labels.items()
                     if folded in (normalise(code.replace("_", " ")), normalise(label))
                     or (code in CODE_SPEECH and re.search(CODE_SPEECH[code], folded))), None)
        if code:
            facts.update(blocker=labels[code], blocker_code=code)
            break
    return facts


def valid_call_opening(reply: str, facts: dict) -> bool:
    """Check continuity and identity without prescribing the spoken phrasing."""
    from ecommerce_callcenter_agent.evaluation.speech_rules import product_mentions
    from ecommerce_callcenter_agent.guardrails.pii import TOKEN
    from ecommerce_callcenter_agent.perception.entity_schema import CODE_SPEECH

    folded = normalise(reply)
    if reply.count("?") != 1 or not reply.endswith("?") or len(reply.split()) > 65:
        return False
    if not any(title in folded for title in ("tro ly ao", "tro ly ai")):
        return False
    name = facts.get("name")
    if set(TOKEN.findall(reply)) != ({name} if name else set()):
        return False
    without_name = TOKEN.sub("", reply)
    product = facts.get("product", "")
    sku = facts.get("product_sku")
    mentioned = {sku_ for _, sku_ in product_mentions(without_name)}
    if mentioned - {sku} or (sku and sku not in mentioned and normalise(product) not in folded):
        return False
    if "[[" in without_name or re.search(r"\bsku-", folded):
        return False
    if set(re.findall(r"\d+", without_name)) - set(re.findall(r"\d+", product)):
        return False
    if facts["kind"] != "returning" and re.search(r"\b(?:lan truoc|goi truoc|hom truoc)\b", folded):
        return False
    if facts["kind"] == "shared" and not re.search(r"\bten\b", folded):
        return False
    if blocker := facts.get("blocker"):
        pattern = CODE_SPEECH.get(facts["blocker_code"])
        return normalise(blocker) in folded or bool(pattern and re.search(pattern, folded))
    return True


def connected_greeting(facts: dict) -> str:
    """Keep the caller connected if an opening draft fails or arrives too late."""
    opening = "Dạ, em là trợ lý ảo của shop."
    who = facts["honorific"]
    if facts["kind"] == "shared":
        return f"{opening} Mình cho em xin tên để em hỗ trợ đúng người nhé?"
    if facts["kind"] == "new":
        return f"{opening} {who.capitalize()} cần em giúp gì ạ?"
    if name := facts.get("name"):
        address = f"{who} {name}" if who != "mình" else name
        opening = f"Dạ, em chào {address}. Em là trợ lý ảo của shop."

    product_name = facts.get("product")
    concern = facts.get("blocker")
    if concern:
        if concern.startswith("cần hỏi "):
            concern = f"muốn {concern.removeprefix('cần ')} trước khi quyết định"
        elif concern == "đắt quá":
            concern = "còn băn khoăn vì giá hơi cao"
        else:
            concern = f"còn vướng chuyện {concern}"
        context = f"xem {product_name} và " if product_name else ""
        return f"{opening} Lần trước {who} {context}{concern}, đúng không ạ?"
    if product_name:
        return f"{opening} {who.capitalize()} muốn xem tiếp {product_name} mình đã trao đổi lần trước, đúng không ạ?"
    return f"{opening} {who.capitalize()} muốn em hỗ trợ tiếp việc lần trước hay có việc mới ạ?"


_DELIVERY_ACK = re.compile(
    r"(?:(?:da|vang|u|ok|oke|okie|okay) )?(?:(?:anh|chi|minh|toi) )?"
    r"(?:doi|cho) (?:nhan )?(?:hang|don)(?: (?:nha|nhe|a|em))*"
)
_THANKS_ONLY = re.compile(
    r"(?:(?:da|vang|u|ok|oke|okie|okay) )?cam on(?: (?:em|shop|nha|nhe|a|nhieu))*"
)


def order_acknowledgement(state: dict) -> str | None:
    """A short social reply after the agent has already delivered a real receipt."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events
    from ecommerce_callcenter_agent.agent.persona import customer_honorific
    from ecommerce_callcenter_agent.perception.intent import reading_for_turn

    text = current_customer_message(state)
    if not text or "?" in text:
        return None
    words = " ".join(re.sub(r"[^\w\s]", " ", normalise(text)).split())
    if not (_acknowledged(text) or _DELIVERY_ACK.fullmatch(words) or _THANKS_ONLY.fullmatch(words)):
        return None
    reading = reading_for_turn(state) or {}
    if any(reading.get(key, 0) >= 0.5 for key in (
        "acts_now", "asks", "asks_person", "health", "callback_agreed", "revokes",
    )) or reading.get("order_topic"):
        return None
    prior = previous_agent_reply(state)
    if not prior or "?" in prior:
        return None
    for event in reversed(tool_events(state)):
        if not event["ok"] or event["name"] != "order_create" or event["turn_id"] == state.get("turn_id"):
            continue
        order_id = event["data"].get("order_id")
        if order_id and isinstance(order_id, str) \
                and re.search(rf"(?<![\w-]){re.escape(order_id)}(?![\w-])", prior, re.I):
            who = customer_honorific(state) or "mình"
            return f"Dạ, em cảm ơn {who} ạ." if _THANKS_ONLY.fullmatch(words) else "Dạ vâng ạ."
        break
    return None


_EXPLICIT_GOODBYE = re.compile(r"\b(?:khong can gi them|tam biet|cup may)\b")


def voice_social_reply(state: dict) -> str | None:
    """Answer explicit sign-offs without another model round or a sales question."""
    from ecommerce_callcenter_agent.agent.persona import customer_honorific
    from ecommerce_callcenter_agent.perception.intent import YES, customer_will_return, reading_for_turn

    reading = reading_for_turn(state)
    if reading is None or any(reading.get(key, 0) >= 0.5 for key in (
        "acts_now", "asks", "asks_price_stock", "asks_person", "health", "callback_agreed",
    )):
        return None
    text = normalise(current_customer_message(state))
    who = customer_honorific(state) or "mình"
    if reading["closing"] >= YES and _EXPLICIT_GOODBYE.search(text):
        return f"Dạ, em chào {who} ạ."
    if customer_will_return(text):
        return f"Dạ, {who} cứ gọi lại khi tiện nhé."
    return None


# -- sentences ------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")


def sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(text or "") if part and part.strip()]
