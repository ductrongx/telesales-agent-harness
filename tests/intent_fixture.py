"""An offline intent reader for the unit tests: no network, deterministic.

Production reads what the customer meant with the classifier (perception.intent) and takes
the safe side when it cannot. Unit tests have no classifier, so they register this reader:
it produces the same reading shape from the word rules the tests were written against.
These rules live here, in the tests, because they are a test double -- word lists cannot
read meaning reliably (paraphrase measurement, 2026-11-23), so nothing in src/ depends on
them for intent.
"""
from __future__ import annotations

import re

from ecommerce_callcenter_agent.agent import handoff_rules, turn_kind
from ecommerce_callcenter_agent.agent.working import is_rejection, normalise

YES, NO = 0.95, 0.05

# -- consent: the question shapes that leave a decision open ------------------------------

#: A question asked to be sure of something ("... phải không em?"): it is not a request.
_CONFIRM_QUESTION = re.compile(r"phải không|đúng không|đúng chứ|hay không|(?:à|hả|nhỉ)\s*\?")
#: Words that make a question a request: "đổi giúp chị được không?", "chốt đơn cho chị nhé?".
_DIRECTIVE = re.compile(
    r"(?<!\w)(?:giúp|hộ|dùm|giùm|đồng ý|tiến hành|lên đơn|chốt|đặt hàng|đặt đơn|tạo đơn|luôn|ok|ừ|vâng)(?!\w)")
#: A question that conditions the order: "nếu tạo đơn trước 5/11 chứ em?", "được không?".
_CONDITION_QUESTION = re.compile(
    r"\bnếu\b|\bchứ\s*(?:em|ạ|anh|chị)?\s*\?|được không|phải không|đúng không|hay không")
#: The customer says to place it, whatever else they ask.
_EXPLICIT_ORDER = re.compile(
    r"\b(?:lên đơn|chốt đơn|chốt luôn|đặt luôn|đặt hàng|đặt đơn|tạo đơn luôn|lấy luôn|mua luôn)"
    r"(?!\s*(?:trước|thì|được|không|chưa))")


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.!?])\s+", (text or "").strip().lower())
            if re.sub(r"[^\w\s]", " ", normalise(part)).split()]


def only_asks(text: str) -> bool:
    """The customer's message ends by asking rather than deciding."""
    parts = [part.rstrip() for part in _sentences(text)]
    if not parts:
        return True

    def checks(sentence: str) -> bool:
        return sentence.endswith("?") and bool(_CONFIRM_QUESTION.search(sentence))

    last = parts[-1]
    asking = last.endswith("?") and (checks(last) or not _DIRECTIVE.search(last))
    ordered = any(_EXPLICIT_ORDER.search(part) and not checks(part) for part in parts)
    return asking and not ordered


def waits_on_answer(text: str) -> bool:
    """A yes that still asks a condition of the order: the decision waits on the answer."""
    lowered = (text or "").lower()
    questions = [part for part in _sentences(lowered) if "?" in part]
    return any(_CONDITION_QUESTION.search(part) for part in questions) \
        and not _EXPLICIT_ORDER.search(lowered)


# -- the rest of the reading ----------------------------------------------------------------

_HOI_NGUOI_NHA = re.compile(r"\bhoi (?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa)\b")
_COMPETITOR = re.compile(r"\b(?:ben kia|cho khac|re hon|so sanh)\b")
_PRICE_COMPLAINT = re.compile(r"(?:^|\W)(?:đắt|mắc)(?:\W|$)", re.IGNORECASE)
_WITHDRAWAL = re.compile(r"\bdoi y\b|\bkhong mua\b|\bkhong lay\b|\bthoi khong\b|\bhuy bo y dinh\b")
_STATUS_QUERY = re.compile(
    r"\b(?:toi dau|den dau|giao chua|nhan chua|tinh trang|trang thai|kiem tra don|tra cuu don)\b")
_CHANGE_REQUEST = re.compile(
    r"\bdoi (?:size|mau|san pham|hang|sang)\b|\bdoi len\b|\btra hang\b|\btra lai\b"
    r"|\bhoan tra\b|\bhuy don\b|\bsua don\b|\bcap nhat don\b|\bdoi dia chi\b"
    r"|\blam thu tuc doi\b|\bthu tuc doi\b")
_ORDER_REQUEST = re.compile(
    r"\b(?:len|lam|chot|tao)\s+don\b|\bdat hang\b|\bdat mua\b|\blay cai nay\b"
    r"|\blay cai do\b|\bchot don\b|\bmua luon\b")
_CALLBACK = re.compile(r"\b(?:goi lai|hen goi|lien he lai|nghe may)\b")
#: Telling the shop to go ahead, as a classifier would read it.
_GO_AHEAD = re.compile(
    r"(?<!\w)(?:lên đơn|làm đơn|chốt|đặt|lấy|mua|tiến hành|làm thủ tục|đổi giúp|đổi cho|"
    r"đồng ý|cũng được|được rồi|ok|ừ|vâng)(?!\w)")


def _p(flag: bool) -> float:
    return YES if flag else NO


def read(previous_agent: str, customer: str) -> dict:
    """The reading of one customer turn, from the word rules."""
    text = customer or ""
    flat = re.sub(r"[^\w\s]", " ", normalise(text))
    flat = re.sub(r"\s+", " ", flat).strip()
    revokes = turn_kind.revokes_order(text) or is_rejection(text) or bool(_WITHDRAWAL.search(flat))
    acts = ((turn_kind.consents_to_order(text, previous_agent or "")
             or bool(_GO_AHEAD.search(text.lower())))
            and not only_asks(text) and not waits_on_answer(text))
    asked = ("?" in text or bool(turn_kind._QUESTION_WORD.search(re.sub(r"[^\w\s?]", " ", normalise(text))))
             or bool(turn_kind._RAW_QUESTION_PARTICLE.search(text.strip())))
    deferral = None
    if turn_kind._DEFERRAL.search(flat):
        deferral = "hoi_nguoi_nha" if _HOI_NGUOI_NHA.search(flat) else "can_nhac"
    objection = None
    if turn_kind._OBJECTION.search(flat) or _PRICE_COMPLAINT.search(text):
        objection = "doi_thu" if _COMPETITOR.search(flat) else "phan_doi_gia"
    if _STATUS_QUERY.search(flat) and re.search(r"\b(?:don|hang)\b", flat):
        topic = "tinh_trang"
    elif _CHANGE_REQUEST.search(flat):
        topic = "thay_doi"
    elif _ORDER_REQUEST.search(flat) or turn_kind.has_order_intent(text):
        topic = "dat_moi"
    else:
        topic = None
    offered = bool(handoff_rules._OFFERED_PERSON.search((previous_agent or "").lower()))
    return {
        # Not "and not revokes": the word rule reads "thôi đặt giúp" (so, order it) as
        # "thôi ... đặt" (stop ordering); a reader of meaning does not.
        "acts_now": _p(acts),
        "asks_person": _p(handoff_rules.asks_for_person(text)
                          or (offered and handoff_rules.accepts_offer(text))),
        "health": _p(handoff_rules.safety_question(text)),
        "order_topic": topic,
        "repeat_unresolved": _p(handoff_rules.repeat_unresolved(text)),
        "revokes": _p(revokes),
        "deferral": deferral,
        "objection": objection,
        "returning": _p(bool(turn_kind._RETURNING_CUE.search(normalise(text)))),
        "closing": _p(bool(turn_kind._CLOSING.search(flat)) and len(flat.split()) <= 12),
        "asks": _p(asked),
        "callback_agreed": _p(bool(_CALLBACK.search(flat)) and not asked),
    }
