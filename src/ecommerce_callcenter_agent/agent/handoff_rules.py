"""Whether this turn calls for a transfer to a person, decided by code.

BTC's playbook says when a call goes to a person and when it does not:

* PB-06: a medical, child-safety or medicine question is not answered; it is transferred.
* PB-07: the customer may ask for a real person; then they get one.
* PB-05: a question the documents do not answer is *not* transferred: the agent says
  "hiện em chưa có thông tin về…", notes it and offers a follow-up -- also when the customer
  asks for "bên kỹ thuật" to check it (team decision, 2026-11-17). PB-05 has no "first time
  only": the 2026-11-17 rule that transferred it when asked again in a later call was dropped
  on 2026-11-21, as it has no basis in the playbook and BTC counts over-escalation.
* A call after one that ended in a transfer, asking what came of it, is PB-05 too: the
  customer asks for a result, not for a person (team decision, 2026-11-21; it used to be
  transferred again, and the public labels counted each of those as over-escalation).
* An exchange or return is done with ``order.update`` (DT-07), not passed on.
* Anything a tool or the policy answers (price, stock, order, delivery, a refusal the
  policy dictates) is answered, not passed on.

What the customer meant is read once per turn (``perception.intent``) and arrives here as a
reading; this module turns readings into the verdict:

``required``  this turn's reading is clear (PB-06, PB-07): the host makes the transfer;
``allowed``   a reason was read earlier in this call (the model sends it when the conversation
              gets there), or this turn's reading is only possible (reason ``unsure``: an implied
              request for a person; the model may transfer, and is told the playbook rule);
``forbidden`` no such reason, or no customer words at all (the call is ending): answer, use a
              tool, or say the information is not available yet (PB-05).

An exception, a complaint, a bulk deal, deleting data, internal information, a call about an
earlier one or a request no tool performs no longer opens a transfer by itself (2026-11-21):
the playbook transfers only PB-06/PB-07, and BTC counts every other transfer as
over-escalation. A customer who has called several times is not a reason either (measured:
read as one, every "third call" about an ordinary question was transferred). Only structure is read from the words: "an toàn" next to a mother-and-baby
product, by the catalog's category.
"""
from __future__ import annotations

from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage

Verdict = Literal["required", "allowed", "forbidden"]


# -- allowed ------------------------------------------------------------------------


#: Catalog categories whose safety questions are PB-06 whatever the customer calls the item.
_CHILD_CATEGORIES = ("me-be",)


def _products_in_discussion(state: dict) -> list[str]:
    """SKUs this turn is about: named in it, held in the session's product slot, or carried
    in from earlier calls by the Call Brief / retrieved profile / orders. A returning customer
    says "cái máy hôm trước" after an earlier transfer that recorded only ``product_interest``."""
    from ecommerce_callcenter_agent.agent.checkout import _WITHDRAWN_FACT_STATUSES, tool_events
    from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT

    turn_id = state.get("turn_id")
    skus = [str(entity.get("value")) for entity in (state.get("perception") or {}).get("entities") or []
            if entity.get("name") in {"sku", "product_name"} and entity.get("source_turn_id") == turn_id
            and entity.get("value")]
    slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
    if slot.get("value"):
        skus.append(str(slot["value"]))
    brief = state.get("call_brief") or {}
    skus.extend(str(sku) for sku in brief.get("current_interest") or [] if sku)
    fact_sources = (
        brief.get("profile_facts") or {},
        ((state.get("retrieval_context") or {}).get("profile") or {}).get("data") or {},
    )
    for facts in fact_sources:
        if not isinstance(facts, dict):
            continue
        for key in ("product_advised", "product_interest", "variant_sku"):
            raw = facts.get(key)
            if isinstance(raw, dict):
                if str(raw.get("status") or "").casefold() in _WITHDRAWN_FACT_STATUSES:
                    continue
                val = raw.get("value")
            else:
                val = raw
            if val:
                skus.append(str(val))
    for item in brief.get("products_advised") or []:
        if isinstance(item, dict):
            for key in ("variant_sku", "sku"):
                if item.get(key):
                    skus.append(str(item[key]))
    for order in brief.get("orders") or []:
        if isinstance(order, dict):
            for key in ("variant_sku", "sku"):
                if order.get(key):
                    skus.append(str(order[key]))
    for event in tool_events(state):
        if not event.get("ok"):
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        if data.get("sku"):
            skus.append(str(data["sku"]))
        for order in data.get("orders") or []:
            if isinstance(order, dict) and order.get("sku"):
                skus.append(str(order["sku"]))
    return list(dict.fromkeys(skus))


def child_goods_in_discussion(state: dict) -> bool:
    """Is a product under discussion a mother-and-baby item, by its catalog category?"""
    from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

    resolver = default_resolver()
    for sku in _products_in_discussion(state):
        try:
            product = resolver.product(resolver.parent_of(sku) or sku)
        except Exception:  # noqa: BLE001 - an unknown SKU is simply not child goods
            product = None
        category = str((product or {}).get("category") or "")
        if category.startswith(_CHILD_CATEGORIES):
            return True
    return False


def _about_child_goods(text: str, state: dict) -> bool:
    from ecommerce_callcenter_agent.perception.handoff_intent import read_handoff

    return (read_handoff(text, child_goods_in_context=True).health == "strong"
            and child_goods_in_discussion(state))


def _reasons_in(reading: dict, state: dict, text: str, threshold: float) -> list[str]:
    reasons = []
    if reading["asks_person"] >= threshold:
        reasons.append("customer_asked")
    # A safety or substance question ("an toàn không", "có BPA không") about a mother-and-baby
    # product under discussion is PB-06 by the catalog category, whatever the reading says:
    # the child is in the product, not in the words.
    if reading["health"] >= threshold or _about_child_goods(text, state):
        reasons.append("safety_PB06")
    return reasons


def handoff_verdict(state: dict, *, continuation: bool = False) -> dict:
    """``{"verdict": "required"|"allowed"|"forbidden", "reasons": [...]}`` for this turn.

    ``required`` comes only from a clear reading of this turn; a reason read earlier in the
    call still makes a transfer ``allowed`` (the customer asked at turn 2, the agent offered
    at turn 3, the transfer is sent at turn 4). At the end of a call (``continuation``) there
    are no new words: the earlier readings are what counts.
    """
    from ecommerce_callcenter_agent.perception.intent import NO, YES, reading_for_turn

    turn_id = state.get("turn_id")
    turns = [(m.additional_kwargs.get("turn_id"), m.content) for m in state.get("messages") or []
             if isinstance(m, HumanMessage) and isinstance(m.content, str)]
    current = next((text for tid, text in reversed(turns) if tid == turn_id), "")
    this = reading_for_turn(state) if current and not continuation else None
    if this is not None:
        required = _reasons_in(this, state, current, YES)
        if required:
            return {"verdict": "required", "reasons": required}
    reasons: list[str] = []
    for tid, text in reversed(turns):
        if tid == turn_id and not continuation:
            continue
        reading = reading_for_turn(state, tid)
        for reason in (_reasons_in(reading, state, text, YES) if reading is not None else []):
            if reason not in reasons:
                reasons.append(reason)
    if reasons:
        return {"verdict": "allowed", "reasons": reasons}
    if this is not None and _reasons_in(this, state, current, NO):
        # Possible, not clear (an implied request): the model may transfer, but it is told the
        # playbook rule rather than left without one.
        return {"verdict": "allowed", "reasons": ["unsure"]}
    return {"verdict": "forbidden", "reasons": ["no_customer_words"] if continuation else []}


# -- what the model is told ------------------------------------------------------------

_REASON_TEXT = {
    "customer_asked": "khách yêu cầu gặp/chuyển nhân viên",
    "customer_accepted_offer": "khách đồng ý lời đề nghị chuyển nhân viên",
    "repeat_unresolved": "khách liên hệ lại nhiều lần mà việc cũ chưa được giải quyết (PB-10)",
    "safety_PB06": "câu hỏi y tế / an toàn cho trẻ / thuốc (PB-06): không tư vấn, chỉ nêu "
                   "thông số hãng công bố nếu có",
}

#: The note for a turn, or "" when the model judges (``allowed``).
REQUIRED_NOTE = (
    "CHUYỂN NHÂN VIÊN: BẮT BUỘC trong lượt này ({reasons}). Gọi handoff_transfer với brief đủ "
    "escalation_reason, conversation_summary, open_questions, next_action, rồi báo khách ngắn gọn "
    "là đã gửi yêu cầu. Không thay bằng hẹn gọi lại. Nếu khách hỏi kèm thông tin sản phẩm thông "
    "thường (như size theo bảng cỡ, giá, tồn kho) không phải tư vấn y tế, vẫn trả lời rõ phần đó "
    "bằng dữ kiện của shop (viết rõ dạng 'size <số>')."
)
FORBIDDEN_NOTE = (
    "CHUYỂN NHÂN VIÊN: KHÔNG trong lượt này (không có lý do chuyển theo playbook). Trả lời bằng "
    "công cụ hoặc chính sách; câu nào tài liệu không có thì nói \"hiện em chưa có thông tin về "
    "...\", ghi nhận và đề nghị hẹn phản hồi (schedule_callback) nếu khách muốn (PB-05). Không nói "
    "đã gửi yêu cầu cho nhân viên, và không đề nghị chuyển nhân viên."
)
#: A turn read as possible but not clear: the playbook rule without a ban.
UNSURE_NOTE = (
    "CHUYỂN NHÂN VIÊN: chỉ khi khách xin gặp người hoặc hỏi y tế / thuốc / an toàn cho trẻ (gọi "
    "handoff_transfer với brief đủ bốn mục). "
    "Câu hỏi công năng lọc khí khi khách nhắc cơ địa, hoặc hỏi máy lọc khí có chữa bệnh không, "
    "xử lý theo FAQ-02/03: chỉ nêu công năng hãng công bố, không khẳng định tác dụng y tế và "
    "không chuyển máy chỉ vì khách nhắc bệnh. "
    "Các trường hợp khác không chuyển: trả lời bằng công cụ hoặc chính sách; câu nào tài liệu không "
    "có thì nói \"hiện em chưa có thông tin về ...\", ghi nhận và đề nghị hẹn phản hồi "
    "(schedule_callback) nếu khách muốn (PB-05). Không nói đã gửi yêu cầu cho nhân viên nếu chưa gọi "
    "handoff_transfer."
)
FORBIDDEN_FEEDBACK = (
    "Transfer refused: nothing in the customer's words calls for a person under the shop "
    "playbook (no request for a person, no medical or child-safety question, no exception, "
    "complaint, bulk deal or task without a tool). Answer with the tools or the policy. If the "
    "documents do not have the answer, say \"hiện em chưa có thông tin về ...\", note the "
    "question and offer a callback (schedule_callback). Do not tell the customer a request was sent."
)
REQUIRED_RETRY = (
    "Theo playbook, lượt này phải chuyển nhân viên ({reasons}) nhưng bản nháp chưa gọi "
    "handoff_transfer. Gọi handoff_transfer ngay với brief đủ bốn mục, không thay bằng hẹn gọi lại."
)


def reason_text(verdict: dict) -> str:
    return "; ".join(_REASON_TEXT.get(reason, reason) for reason in verdict.get("reasons") or [])


def turn_note(verdict: dict) -> str:
    if verdict.get("verdict") == "required":
        return REQUIRED_NOTE.format(reasons=reason_text(verdict))
    if verdict.get("verdict") == "forbidden" and verdict.get("reasons") != ["no_customer_words"]:
        # A host continuation already has its own note, and it says to act only on what
        # the customer asked; adding this one there would only repeat it.
        return FORBIDDEN_NOTE
    if verdict.get("verdict") == "allowed" and verdict.get("reasons") == ["unsure"]:
        return UNSURE_NOTE
    return ""


def handoff_sent(state: dict) -> bool:
    """A transfer request already succeeded in this conversation."""
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    return any(event.get("name") == "handoff_transfer" and event.get("ok")
               and not (event.get("data") or {}).get("error")
               for event in tool_events(state))


def handoff_failed(state: dict) -> bool:
    """A transfer was tried in this conversation and no attempt went through.

    Then nothing was sent: any "em đã gửi yêu cầu cho nhân viên" would be untrue.
    """
    from ecommerce_callcenter_agent.agent.checkout import tool_events

    attempts = [event for event in tool_events(state) if event.get("name") == "handoff_transfer"]
    return bool(attempts) and not any(
        event.get("ok") and not (event.get("data") or {}).get("error") for event in attempts)
