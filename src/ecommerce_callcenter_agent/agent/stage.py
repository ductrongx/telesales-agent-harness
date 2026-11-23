"""Sales stage, decided by code (design 18.5). No LLM call, no network. A stage is a hint to the
model and to the skill chooser; it never authorises anything (identity, stock, price and every
write are still decided by tools and guards).

The reducer is split in two so each half is testable on its own:

* ``signals_from_state`` reads the session state into a flat ``StageSignals``.
* ``next_stage_pre`` is a pure rule table over ``(previous decision, signals)``.
* ``next_stage_post`` moves the stage again once this turn's tools have actually run.

Nothing here is wired into the graph yet.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Literal

from ecommerce_callcenter_agent.agent.contracts import Stage
from ecommerce_callcenter_agent.agent.turn_kind import (
    _CLOSING, _DEFERRAL, _OBJECTION, affirms, classify_turn, current_customer_message,
    is_confirmation_prompt, is_first_turn_of_call, previous_agent_reply, revokes_order,
)
from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT, is_rejection, normalise
from ecommerce_callcenter_agent.skills.selector import (
    _CHANGE_REQUEST, _EXISTING_ORDER, _STATUS_QUERY, _WITHDRAWAL,
)

Flag = Literal["khach_quay_lai", "doi_kenh", "can_xac_minh", "mau_thuan", "doi_nhu_cau",
               "phan_doi_gia", "doi_thu", "hoi_nguoi_nha", "can_nhac", "gia_km_doi",
               "thieu_thong_tin", "don_chua_ro", "het_kien_nhan"]

#: The least a customer must have said to leave S2, by catalogue category prefix. A category not
#: listed here only needs a known product or category.
MIN_SLOTS: dict[str, tuple[str, ...]] = {
    "gia-dung/may-loc-khong-khi": ("room_area_m2",),
    "thoi-trang/giay": ("size",),
    "thoi-trang/ao-khoac": ("size",),
}

_DEFERRAL_FLAGS = frozenset({"hoi_nguoi_nha", "can_nhac"})
_OBJECTION_FLAGS = frozenset({"phan_doi_gia", "doi_thu"})

STAGE_LABELS: dict[str, str] = {
    "S1": "mở đầu cuộc gọi",
    "S2": "tìm hiểu nhu cầu",
    "S3": "tư vấn sản phẩm",
    "S4": "khách đang cân nhắc",
    "S5": "chốt đơn",
    "S6": "kết thúc cuộc gọi",
    "H1": "việc riêng hoặc chuyển nhân viên",
}
FLAG_LABELS: dict[str, str] = {
    "khach_quay_lai": "khách quay lại",
    "doi_kenh": "khách đổi kênh",
    "can_xac_minh": "cần xác minh danh tính",
    "mau_thuan": "thông tin mâu thuẫn",
    "doi_nhu_cau": "khách đổi nhu cầu",
    "phan_doi_gia": "khách phản đối giá",
    "doi_thu": "khách so với đối thủ",
    "hoi_nguoi_nha": "hỏi người nhà",
    "can_nhac": "cân nhắc thêm",
    "gia_km_doi": "giá hoặc khuyến mãi đã đổi",
    "thieu_thong_tin": "thiếu thông tin",
    "don_chua_ro": "đơn chưa rõ kết quả",
    "het_kien_nhan": "khách đang mất kiên nhẫn",
}


#: What each stage is for, in the model's language and without numbers (design 18.5.4).
#: Short on purpose: it rides in the data block of every turn.
STAGE_CHECKLIST: dict[str, dict[str, list[str]]] = {
    "S1": {
        "do": ["Khách quay lại: chào bằng tên và một câu nối tiếp, tối đa hai ý.",
               "Khách mới: chào và hỏi nhu cầu bằng một câu mở."],
        "dont": ["Đọc lại toàn bộ hồ sơ cho khách nghe."]},
    "S2": {
        "do": ["Chỉ hỏi slot còn thiếu, mỗi lượt một câu.",
               "Slot đã biết chỉ hỏi dạng xác nhận, và chỉ khi cần."],
        "dont": ["Hỏi bằng câu mở điều đã có trong những gì khách đã nói."]},
    "S3": {
        "do": ["Đề xuất một đến hai sản phẩm, mỗi cái kèm lý do gắn với điều khách nói.",
               "Mọi con số lấy từ công cụ; chính sách lấy từ tài liệu."],
        "dont": ["Nói xấu hay so sánh giá với đối thủ.", "Tự bịa thông số."]},
    "S4": {
        "do": ["Phản đối giá: nêu giá trị đi kèm và khuyến mãi hiện hành.",
               "Cần hỏi người nhà: hỏi ngày và khung giờ cụ thể rồi đặt lịch gọi lại.",
               "Từ chối: ghi nhận, không ép."],
        "dont": ["Tạo áp lực giả khi tồn kho chưa xác nhận.", "Hứa giảm giá ngoài chương trình."]},
    "S5": {
        "do": ["Khách đã bảo lên đơn: tạo đơn ngay, rồi đọc lại đơn một lần trong câu báo đã lên "
               "đơn (biến thể, số lượng, giá cuối, địa chỉ, thanh toán).",
               "Khách chưa bảo lên đơn: đọc lại đơn một lần rồi hỏi khách chốt."],
        "dont": ["Hỏi xác nhận lại khi khách đã bảo lên đơn."]},
    "S6": {
        "do": ["Tóm tắt kết quả và bước tiếp theo trong một đến hai câu."],
        "dont": ["Mở thêm câu hỏi mới."]},
    "H1": {
        "do": ["Xác minh đơn bằng công cụ rồi xử lý trong chính sách.",
               "Ngoài thẩm quyền thì bàn giao kèm tóm tắt đầy đủ."],
        "dont": ["Hứa ngoại lệ chính sách."]},
}


@dataclass(frozen=True)
class StageSignals:
    first_turn: bool = False
    continuation: bool = False
    returning_with_journey: bool = False
    resume_hint: Stage | None = None
    identity_status: str = "unresolved"
    turn_kind: str = "statement"
    order_intent: bool = False
    order_revoked: bool = False
    affirms_after_confirm_prompt: bool = False
    rejection: bool = False
    deferral_kind: Literal["hoi_nguoi_nha", "can_nhac"] | None = None
    objection_kind: Literal["phan_doi_gia", "doi_thu"] | None = None
    closing: bool = False
    handoff_verdict: str = "forbidden"
    post_sale: bool = False
    need_changed: bool = False
    has_min_slots: bool = False
    product_or_price_asked: bool = False
    impatient: bool = False


@dataclass(frozen=True)
class StageDecision:
    stage: Stage
    flags: frozenset[str] = frozenset()
    resume_stage: Stage | None = None
    rule: str = "init"
    reason: str = ""


INITIAL = StageDecision(stage="S1")


# -- the rule table ---------------------------------------------------------------------


def _enter_h1(prev: StageDecision, rule: str, reason: str) -> StageDecision:
    resume = prev.stage if prev.stage != "H1" else prev.resume_stage
    return replace(prev, stage="H1", resume_stage=resume, rule=rule, reason=reason)


def _select(prev: StageDecision, s: StageSignals) -> StageDecision:
    """The first rule that matches, before the stability rules are applied."""
    if s.handoff_verdict == "required":
        return _enter_h1(prev, "R01_handoff_required", "handoff_required")
    if s.post_sale:
        return _enter_h1(prev, "R02_post_sale", "post_sale")
    if s.closing and not s.order_intent:
        return replace(prev, stage="S6", rule="R03_closing", reason="closing")
    if s.order_intent and not s.order_revoked:
        return replace(prev, stage="S5", rule="R04_order_intent", reason="order_intent",
                       flags=prev.flags - _DEFERRAL_FLAGS - _OBJECTION_FLAGS)
    if prev.stage == "S5" and s.affirms_after_confirm_prompt:
        return replace(prev, stage="S5", rule="R05_affirm_confirm", reason="ready_to_create")
    if s.deferral_kind:
        # A deferral replaces an objection the customer raised a moment ago: the open matter
        # is now "I need to ask", not "it is too dear".
        return replace(prev, stage="S4", rule="R06_deferral", reason=s.deferral_kind,
                       flags=(prev.flags - _OBJECTION_FLAGS - _DEFERRAL_FLAGS)
                       | {s.deferral_kind})
    if s.rejection or (s.order_revoked and prev.stage == "S5"):
        return replace(prev, stage="S4", rule="R07_rejection", reason="tu_choi",
                       flags=prev.flags - _OBJECTION_FLAGS)
    if s.objection_kind:
        stage: Stage = prev.stage if prev.stage in ("S3", "S4") else "S3"
        return replace(prev, stage=stage, rule="R08_objection", reason=s.objection_kind,
                       flags=prev.flags | {s.objection_kind})
    if s.need_changed and prev.stage in ("S3", "S4", "S5"):
        return replace(prev, stage="S2", rule="R09_need_changed", reason="doi_nhu_cau",
                       flags=prev.flags | {"doi_nhu_cau"})
    opening_a_returning_call = s.first_turn and s.returning_with_journey
    if prev.stage in ("S1", "S2") and (s.has_min_slots or s.product_or_price_asked) \
            and not opening_a_returning_call:
        # The returning caller's first turn is spent on resuming, not on re-deciding.
        return replace(prev, stage="S3", rule="R10_enough_to_advise", reason="enough_slots",
                       flags=prev.flags - {"doi_nhu_cau"})
    if opening_a_returning_call:
        return replace(prev, stage="S1", rule="R11_returning", reason="returning_with_journey",
                       resume_stage=s.resume_hint, flags=prev.flags | {"khach_quay_lai"})
    if s.first_turn:
        return replace(prev, stage="S2", rule="R12_new_customer", reason="first_turn")
    if prev.stage == "S1" and prev.resume_stage:
        return replace(prev, stage=prev.resume_stage, resume_stage=None,
                       rule="R11b_resume", reason="resume_after_opening")
    return replace(prev, rule="R13_keep", reason="")


def _stabilise(prev: StageDecision, chosen: StageDecision, s: StageSignals) -> StageDecision:
    """Rules that stop the stage jittering (design 18.5.3)."""
    rule = chosen.rule.split("_", 1)[0]
    # 1. A question or an acknowledgement is not a reason to change topic.
    if s.turn_kind in ("question", "acknowledgement") and rule in ("R09", "R10", "R12"):
        return replace(prev, rule="STABLE_question", reason="question_or_ack")
    # 2. Once the customer is ordering, only a refusal or a changed need takes them back.
    if prev.stage == "S5" and chosen.stage in ("S2", "S3") and rule not in ("R07", "R09"):
        return replace(chosen, stage="S5", rule="STABLE_no_back_from_S5")
    # 3. Leaving a private/handoff detour returns to where the call was.
    if prev.stage == "H1" and rule not in ("R00", "R01", "R02") and prev.resume_stage \
            and (chosen.stage in ("S1", "S2", "S3") or rule == "R13"):
        return replace(chosen, stage=prev.resume_stage, resume_stage=None,
                       rule=f"{chosen.rule}+H1_resume")
    return chosen


def next_stage_pre(prev: StageDecision, s: StageSignals) -> StageDecision:
    """The stage for this turn, from the previous decision and what the customer just said."""
    if s.continuation:
        return replace(prev, rule="R00_continuation", reason="no_customer_words")
    result = _stabilise(prev, _select(prev, s), s)
    if result.stage != "H1" and not (result.stage == "S1" and result.rule.startswith("R11_")):
        result = replace(result, resume_stage=None)
    if s.impatient:
        result = replace(result, flags=result.flags | {"het_kien_nhan"})
    return result


def next_stage_post(current: StageDecision, tool_events: list[dict]) -> StageDecision:
    """Move the stage again after the tool loop, from what actually ran this turn.

    ``tool_events`` holds only this turn's calls, each ``{"name", "ok"}``.
    """
    def ran(name: str) -> list[dict]:
        return [e for e in tool_events or [] if isinstance(e, dict)
                and str(e.get("name") or "").replace(".", "_") == name]

    creates = ran("order_create")
    if any(e.get("ok") for e in creates):
        return replace(current, stage="S6", rule="POST_order_created", reason="order_created",
                       resume_stage=None)
    if creates:
        return replace(current, stage="H1", resume_stage="S5",
                       flags=current.flags | {"don_chua_ro"}, rule="POST_order_unclear",
                       reason="order_create_failed")
    if any(e.get("ok") for e in ran("handoff_transfer")):
        return _enter_h1(current, "POST_handed_off", "handed_off")
    if current.stage == "S4" and any(e.get("ok") for e in ran("schedule_callback")):
        return replace(current, rule="POST_callback_scheduled", reason="callback_scheduled")
    return current


# -- reading the state ------------------------------------------------------------------

_HOI_NGUOI_NHA = re.compile(r"\bhoi (?:vo|chong|nguoi nha|gia dinh|ong xa|ba xa)\b")
_COMPETITOR = re.compile(r"\b(?:ben kia|cho khac|re hon|so sanh)\b")
#: Nouns that contain the word "không" without negating anything: "máy lọc không khí" is not
#: a refusal. Taken out before the text is tested for a "no".
_NOT_A_NEGATION = re.compile(r"không\s+(?:khí|gian)", re.IGNORECASE)
#: "đắt" and "đặt" fold to the same word, so a price complaint is read from the accented text.
_PRICE_COMPLAINT = re.compile(r"(?:^|\W)(?:đắt|mắc)(?:\W|$)", re.IGNORECASE)
_IMPATIENT = re.compile(r"\b(?:hoi (?:lai|hoai|mai)|noi roi|da noi|bao nhieu lan|met qua|"
                        r"lam on nhanh)\b")
_PRICE_OR_STOCK = re.compile(r"\b(?:gia|bao nhieu tien|con hang|het hang|ton kho)\b")
_ORDER_WORD = re.compile(r"\b(?:don|hang)\b")
_FAMILY_BLOCKER = re.compile(r"\b(?:nguoi nha|chong|vo|ong xa|ba xa|gia dinh|can nhac|hoi)\b")
_PRODUCT_ENTITIES = frozenset({"sku", "product_name", "product"})
_CATEGORY_ENTITIES = frozenset({"category", "product_category"})


@lru_cache(maxsize=1)
def _catalog() -> tuple[dict[str, str], tuple[str, ...]]:
    """``sku -> category`` and the known categories, read once from the catalogue file."""
    path = Path(__file__).resolve().parents[3] / "dataset" / "btc" / "catalog" / "products.json"
    try:
        products = json.loads(path.read_text(encoding="utf-8")).get("products") or []
        by_sku = {str(p["sku"]): str(p["category"]) for p in products
                  if p.get("sku") and p.get("category")}
    except (OSError, ValueError, TypeError, KeyError):
        return {}, ()
    return by_sku, tuple(sorted(set(by_sku.values())))


def _category_of(value: object) -> str | None:
    """A catalogue category for a sku or a category name, or None."""
    text = str(value or "").strip()
    if not text:
        return None
    by_sku, categories = _catalog()
    if text in by_sku:
        return by_sku[text]
    folded = normalise(text).replace(" ", "-")
    for category in categories:
        if folded == category or folded == category.rsplit("/", 1)[-1]:
            return category
    return None


def _customer_texts(state: dict) -> list[tuple[str, str]]:
    """``(turn_id, text)`` of every customer message, oldest first."""
    return [(m.additional_kwargs.get("turn_id"), m.content) for m in state.get("messages") or []
            if getattr(m, "type", None) == "human" and isinstance(m.content, str)]


def _category_in_words(text: str) -> str | None:
    """A category named in plain words ("máy lọc không khí", "giày"), or None."""
    _, categories = _catalog()
    folded = f" {re.sub(r'[^\w\s]', ' ', normalise(text))} "
    for category in categories:
        phrase = category.rsplit("/", 1)[-1].replace("-", " ")
        if f" {phrase} " in folded:
            return category
    return None


def _entities(state: dict) -> list[dict]:
    turn_id = state.get("turn_id")
    entities = (state.get("perception") or {}).get("entities") or []
    return [e for e in entities if isinstance(e, dict)
            and (e.get("source_turn_id") in (None, turn_id))]


def _current_categories(state: dict) -> tuple[str | None, str | None]:
    """``(category being discussed before this turn, category named this turn)``."""
    this_turn = None
    for entity in _entities(state):
        name = entity.get("name")
        if name in _CATEGORY_ENTITIES or name in _PRODUCT_ENTITIES:
            this_turn = _category_of(entity.get("value")) or this_turn
    turn_id = state.get("turn_id")
    spoken = _customer_texts(state)
    if this_turn is None:
        for origin, text in reversed(spoken):
            if origin == turn_id:
                this_turn = _category_in_words(text)
                break
    slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
    earlier = _category_of(slot.get("value"))
    if earlier is None:
        for origin, text in reversed(spoken):
            if origin != turn_id and (earlier := _category_in_words(text)):
                break
    if earlier is None:
        for line in state.get("cart") or []:
            earlier = _category_of(line.get("sku")) if isinstance(line, dict) else None
            if earlier:
                break
    if earlier is None:
        for sku in (state.get("call_brief") or {}).get("current_interest") or []:
            earlier = _category_of(sku)
            if earlier:
                break
    return earlier, this_turn


def _known_slot_names(state: dict) -> set[str]:
    names = {str(slot.get("name")) for slot in (state.get("working_slots") or {}).values()
             if isinstance(slot, dict) and slot.get("name")}
    names |= {str(e.get("name")) for e in _entities(state) if e.get("name")}
    brief = state.get("call_brief") or {}
    names |= {str(n) for n in brief.get("must_not_ask") or []}
    profile = (state.get("retrieval_context") or {}).get("profile") or {}
    names |= {str(n) for n in profile.get("must_not_ask") or []}
    return names


def _has_min_slots(state: dict) -> bool:
    earlier, this_turn = _current_categories(state)
    category = this_turn or earlier
    if category is None:
        return False
    for prefix, required in MIN_SLOTS.items():
        if category.startswith(prefix):
            return set(required) <= _known_slot_names(state)
    return True


def _resume_from_brief(state: dict) -> tuple[bool, Stage | None]:
    brief = state.get("call_brief") or {}
    if not brief.get("is_returning"):
        return False, None
    blockers = [str(b) for b in brief.get("open_blockers") or []]
    advised = brief.get("products_advised") or []
    interest = brief.get("current_interest") or []
    if not (blockers or advised or interest):
        return False, None
    if any(_FAMILY_BLOCKER.search(normalise(b)) for b in blockers):
        return True, "S4"
    if any(isinstance(q, dict) and q.get("price_quoted_vnd") for q in advised):
        return True, "S4"
    return True, "S3"


def _neutral(continuation: bool = False) -> StageSignals:
    return StageSignals(continuation=continuation)


def signals_from_state(state: dict, *, continuation: bool = False) -> StageSignals:
    """Everything the rule table needs, from the session state. Never raises."""
    try:
        return _read_signals(state, continuation)
    except Exception:
        return _neutral(continuation)


def _read_signals(state: dict, continuation: bool) -> StageSignals:
    text = current_customer_message(state)
    sanitised = _NOT_A_NEGATION.sub("khí", text)
    flat = re.sub(r"[^\w\s]", " ", normalise(text))
    kind = classify_turn(state, continuation=continuation)
    withdrew = bool(_WITHDRAWAL.search(flat))

    deferral = None
    if _DEFERRAL.search(flat):
        deferral = "hoi_nguoi_nha" if _HOI_NGUOI_NHA.search(flat) else "can_nhac"
    objection = None
    if _OBJECTION.search(flat) or _PRICE_COMPLAINT.search(text):
        objection = "doi_thu" if _COMPETITOR.search(flat) else "phan_doi_gia"

    existing_order = bool(_EXISTING_ORDER.search(flat))
    # "bao lâu" or "khi nào" alone are ordinary questions about the product; a status query
    # only counts as post-sale when it is about an order.
    status_query = bool(_STATUS_QUERY.search(flat)) and bool(_ORDER_WORD.search(flat))
    post_sale = (status_query or bool(_CHANGE_REQUEST.search(flat)) or existing_order) \
        and not withdrew

    earlier, this_turn = _current_categories(state)
    need_changed = bool(earlier and this_turn and earlier != this_turn) \
        or bool(state.get("changed_slots"))
    asked = any(e.get("name") in _PRODUCT_ENTITIES for e in _entities(state)) \
        or bool(_PRICE_OR_STOCK.search(flat))
    returning, resume = _resume_from_brief(state)
    previous = previous_agent_reply(state)

    from ecommerce_callcenter_agent.perception.intent import YES, reading_for_turn

    reading = reading_for_turn(state)
    if reading is not None:
        # What the customer meant (perception.intent); structure stays read from state.
        return StageSignals(
            first_turn=is_first_turn_of_call(state),
            continuation=continuation,
            returning_with_journey=returning,
            resume_hint=resume,
            identity_status=str((state.get("identity") or {}).get("status") or "unresolved"),
            turn_kind=str(kind.get("kind") or "statement"),
            order_intent=bool(kind.get("order_intent")),
            order_revoked=reading["revokes"] >= YES,
            affirms_after_confirm_prompt=bool(kind.get("order_intent")),
            rejection=reading["revokes"] >= YES,
            deferral_kind=reading["deferral"],
            objection_kind=reading["objection"],
            closing=reading["closing"] >= YES,
            handoff_verdict=str((kind.get("handoff") or {}).get("verdict") or "forbidden"),
            post_sale=reading["order_topic"] in {"thay_doi", "tinh_trang"}
            and reading["revokes"] < YES,
            need_changed=need_changed,
            has_min_slots=_has_min_slots(state),
            product_or_price_asked=asked,
            impatient=reading["repeat_unresolved"] >= YES,
        )

    return StageSignals(
        first_turn=is_first_turn_of_call(state),
        continuation=continuation,
        returning_with_journey=returning,
        resume_hint=resume,
        identity_status=str((state.get("identity") or {}).get("status") or "unresolved"),
        turn_kind=str(kind.get("kind") or "statement"),
        order_intent=bool(kind.get("order_intent")),
        order_revoked=revokes_order(sanitised),
        affirms_after_confirm_prompt=bool(
            text and is_confirmation_prompt(previous) and affirms(text)),
        rejection=is_rejection(sanitised) or withdrew,
        deferral_kind=deferral,
        objection_kind=objection,
        # Checked here rather than read from ``turn_kind``: "ok cảm ơn em nhé" is an
        # acknowledgement there, and closing would never fire.
        closing=bool(_CLOSING.search(flat)),
        handoff_verdict=str((kind.get("handoff") or {}).get("verdict") or "forbidden"),
        post_sale=post_sale,
        need_changed=need_changed,
        has_min_slots=_has_min_slots(state),
        product_or_price_asked=asked,
        impatient=bool(_IMPATIENT.search(flat)),
    )


def decision_from_state(state: dict) -> StageDecision:
    """The stage carried in state, as a decision."""
    return StageDecision(stage=state.get("stage") or "S1",
                         flags=frozenset(state.get("stage_flags") or []),
                         resume_stage=state.get("resume_stage"))


def with_resume(decision: StageDecision, state: dict) -> StageDecision:
    """Give a returning caller's opening stage the stage the last call ended in.

    The brief is only built after the first pass of the loop, so before it exists the stage
    cannot know about an unfinished journey. Asked again once the brief is in state, it can.
    """
    if decision.stage != "S1" or decision.resume_stage:
        return decision
    found = signals_from_state(state)
    if not (found.returning_with_journey and found.resume_hint):
        return decision
    return StageDecision(stage="S1", flags=decision.flags | {"khach_quay_lai"},
                         resume_stage=found.resume_hint, rule=decision.rule)


def stage_hint_line(decision: StageDecision) -> str:
    """One line for the prompt, e.g. ``Giai đoạn: S4 — khách đang cân nhắc (hỏi người nhà).``"""
    label = STAGE_LABELS.get(decision.stage, decision.stage)
    notes = [FLAG_LABELS[f] for f in sorted(decision.flags) if f in FLAG_LABELS]
    suffix = f" ({'; '.join(notes)})" if notes else ""
    return f"Giai đoạn: {decision.stage} — {label}{suffix}."
