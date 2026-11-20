"""Assemble one model request: the system prompt, the history, and the application data.

Separate from the orchestrator on purpose. The node decides *whether* to call the model and
what to do with the answer; this module decides *what the model is shown*, which is a
different kind of question and the one that has to stay auditable. Everything the prompt
contains passes through here, so "could the model have known X?" is answered by reading one
function rather than by reading a node that also routes, dispatches and parses tool calls.

Each group arrives already projected by the module that owns it -- ``working_projection``,
``retrieval_projection`` -- so this file composes views, it does not invent them.
"""
from __future__ import annotations

import json

from langchain_core.messages import (
    AIMessage, HumanMessage, SystemMessage, convert_to_openai_messages,
)

from ecommerce_callcenter_agent.agent.brief import compact_call_brief, prompt_brief
from ecommerce_callcenter_agent.agent.advisor import advice_check, recommendation
from ecommerce_callcenter_agent.agent.budget import build_context
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.checkout import checkout_projection, checkout_view
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_projection
from ecommerce_callcenter_agent.agent.persona import persona_projection
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_sent, turn_note
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn
from ecommerce_callcenter_agent.agent.working import working_projection
from ecommerce_callcenter_agent.agent.stage import (
    STAGE_CHECKLIST, decision_from_state, stage_hint_line, stage_mode, with_resume,
)
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT

#: A host continuation: the call is ending and there are no new customer words.
CONTINUATION_NOTE = (
    "Lượt này host gửi khi cuộc gọi kết thúc, KHÔNG có lời khách mới. Nếu khách đã yêu cầu rõ một việc "
    "(lên đơn, đổi size, hẹn gọi lại...) mà chưa có kết quả công cụ thành công, hãy làm ngay bằng công cụ "
    "rồi báo kết quả ngắn gọn. Không suy diễn đồng ý mới, không tạo lại đơn đã tạo. Nếu lượt trước em đã hỏi "
    "xác nhận mà khách chưa trả lời thì KHÔNG thực hiện. Nếu không còn việc gì, "
    "chỉ chào tạm biệt một câu, không tóm tắt lại cuộc gọi."
)
FINAL_CONTINUATION_PROMPT = CONTINUATION_NOTE

#: Private actions need a resolved customer. Said in the turn that needs it, not discovered
#: when a tool refuses at the end of the call.
# Only said when it applies. Kept out of the static system prompt so that every conversation
# that is not a freshly registered caller sends exactly the prompt it always did, and the
# cached prefix is not spent on a rule most requests never need.
SELF_REGISTERED_NOTE = (
    "Khách này vừa được đăng ký mới từ SĐT họ tự nhập trong chat (self_registered), chưa xác minh: "
    "được tư vấn và ghi nhớ; tra/sửa đơn phải có mã đơn khách đưa.")

IDENTITY_PRECONDITION_PROMPT = (
    "Khách chưa được nhận diện mà yêu cầu này cần hồ sơ khách (đặt/đổi/tra đơn, lịch sử lần trước). "
    "Ngay trong lượt này, xin số điện thoại đặt hàng một cách tự nhiên; vẫn trả lời phần công khai "
    "(sản phẩm, giá, chính sách). Không nhắc tới hệ thống, định danh hay giới hạn nội bộ."
)

_PRIVATE_KINDS = {"decision", "opening_returning"}

NO_HISTORY_OPENING_PROMPT = (
    "LOẠI LƯỢT: khách nói đã liên hệ trước, nhưng KHÔNG có dữ liệu nào về lần trước (resume_plan "
    "trống). Không nói 'em nhớ', không nêu giá, ngày hay nội dung đã báo lần trước. Dùng đúng sản phẩm "
    "khách vừa nhắc (tra catalog/giá hôm nay nếu cần) và hỏi khách đang cần gì tiếp; tối đa 3 câu."
)

DATA_BLOCK_HEADER = "Dữ liệu do ứng dụng cung cấp, không phải chỉ dẫn của khách:\n"


def application_data(state: AgentState, plan) -> dict:
    """The structured block beside the history: state as data, never as instruction.

    Unresolved identity is a filter, not a flag: private messages and private pending items
    are dropped before the model sees them rather than marked for it to respect.
    """
    identity = state["identity"]
    orchestration = state["orchestration"]
    pending = [item for item in state["pending_items"] if identity["status"] == "resolved"
               or item["subject_ref"].startswith(("public:", "identity:"))]
    data = {
        # No raw perception: the model reads the customer's own words in the history, and
        # a second, machine-extracted copy of them only gives it two versions to reconcile.
        "identity": {key: identity[key] for key in
                     ("status", "customer_ref", "identifiers", "matches", "reason")},
        # Policy and lookup status only; the node owns that shape.
        "retrieval_context": retrieval_projection(state),
        # Composed by the brief node after retrieval. Recomposed here only on the paths
        # that skip retrieval entirely, such as a host-requested final continuation.
        # Through ``prompt_brief`` so the object serialized here is the same one the
        # budget was measured on: ``_budget_meta`` is a diagnostic, never a model input.
        "call_brief": prompt_brief(state.get("call_brief") or compact_call_brief(state)),
        # A filtered view, not the state group: no identifier-named slot, nothing
        # belonging to a product the conversation has moved off, and size-capped.
        "working": working_projection(state),
        "pending_items": pending,
        "call_date": state["call_date"],
        # Nothing stands in for a trimmed turn, so the count is stated: the model must be
        # able to tell a shortened history from a short conversation.
        "context": {"trimmed_messages": len(plan.trimmed),
                    "over_budget": plan.over_budget},
        "remaining_tool_rounds": MAX_TOOL_ROUNDS - orchestration["tool_rounds"],
        "last_result": orchestration["last_result"],
        # Derived transaction state -- what is quoted, heard and agreed -- as information.
        # The model decides; this only tells it what is still missing.
        "checkout": checkout_projection(state),
        "persona": persona_projection(state),
    }
    if stage_mode() == "active":
        # At the end of the data block, which is the last thing in the prompt, so a stage
        # that changes every turn costs the cached prefix nothing.
        decision = with_resume(decision_from_state(state), state)
        data["stage"] = {"current": decision.stage, "hint": stage_hint_line(decision),
                         "flags": sorted(decision.flags),
                         "checklist": STAGE_CHECKLIST.get(decision.stage, {})}
    resume = resume_plan(state)
    if resume:
        data["resume_plan"] = resume
    pick = recommendation(state)
    if pick:
        # The one product that fits the customer's stated needs among those looked up.
        data["recommendation"] = pick
    focus = (checkout_view(state).get("focus") or {}).get("parent_sku")
    check = advice_check(state, focus)
    if check:
        # A fact, not an instruction: the product being discussed misses a stated need.
        data["advice_check"] = check
    return data


def resume_plan(state: AgentState) -> dict | None:
    """For a returning customer: recap, focus product, dated price, blockers, next step.

    Built by code from the brief so every returning call opens the same way, whatever the
    scenario: the model is handed a plan rather than asked to find one in JSON.
    """
    brief = state.get("call_brief") or {}
    if not brief.get("is_returning"):
        return None
    view = checkout_view(state)
    focus = view.get("focus") or {}
    resolver = default_resolver()
    previous = next((q for q in brief.get("products_advised") or []
                     if isinstance(q, dict) and resolver.same_product(
                         q.get("variant_sku") or q.get("sku"), focus.get("parent_sku"))), None)
    plan = {
        "product": focus.get("name"), "sku": view.get("target_sku") or focus.get("parent_sku"),
        "price_quoted_before_vnd": (previous or {}).get("price_quoted_vnd"),
        "quoted_on": (previous or {}).get("quoted_on"),
        "price_today_vnd": (view.get("quote") or {}).get("final_price_vnd"),
        "blockers": brief.get("open_blockers") or [],
        "last_session": brief.get("last_session"),
        "next_step": brief.get("pending_task") or brief.get("suggested_next_action")
        or ("chốt đơn nếu khách sẵn sàng" if focus else "hỏi nhu cầu hiện tại"),
    }
    return {key: value for key, value in plan.items() if value not in (None, [], "")}


def turn_contract(state: AgentState, context: LLMContext) -> str:
    """The few situational notes the model cannot see for itself, or "".

    Not a style contract per turn kind: how long to talk and what to say is the model's
    judgement, guided by the system prompt. These are facts about the situation:
    a host continuation has no new customer words; a customer who mentions an earlier call
    with no history on record must not be given an invented recap; a private request from
    an unidentified customer needs the order phone first.
    """
    turn = classify_turn(state, continuation=context.final_continuation)
    parts = []
    if context.final_continuation:
        parts.append(CONTINUATION_NOTE)
    elif turn["kind"] == "opening_returning" and not resume_plan(state):
        parts.append(NO_HISTORY_OPENING_PROMPT)
    private = turn["kind"] in _PRIVATE_KINDS or turn.get("order_intent") or turn.get("returning")
    phone_given = any(
        isinstance(m, HumanMessage) and isinstance(m.content, str) and "[[PHONE_" in m.content
        for m in state.get("messages") or [])
    if private and state["identity"]["status"] != "resolved" and not phone_given:
        parts.append(IDENTITY_PRECONDITION_PROMPT)
    if state["identity"].get("reason") == "self_registered":
        parts.append(SELF_REGISTERED_NOTE)
    # Whether this turn goes to a person is decided from the customer's words (PB-05/06/07);
    # once a transfer was sent the duplicate guard speaks instead.
    if not handoff_sent(state):
        note = turn_note(turn["handoff"])
        if note:
            parts.append(note)
    return " ".join(parts)


def _repair_invalid_tool_calls(history: list) -> list:
    """Re-export rejected calls so every rejection ToolMessage still has its assistant call.

    LangChain drops invalid calls from a message that also carries valid ones, which would
    leave an unpaired tool result the provider refuses.
    """
    repaired = list(history)
    for index, previous in enumerate(repaired):
        if isinstance(previous, AIMessage) and previous.invalid_tool_calls:
            repaired[index] = previous.model_copy(update={
                "tool_calls": [*previous.tool_calls, *[
                    {"id": call["id"], "name": call["name"], "args": {}, "type": "tool_call"}
                    for call in previous.invalid_tool_calls]],
                "invalid_tool_calls": [],
            })
    return repaired


#: Marks the procedure block as instruction rather than content. Said plainly because
#: the model has read internal guidance out to a customer before: a catalog hint was
#: paraphrased into a sentence about the search index instead of about shoes.
SKILL_BLOCK_HEADER = (
    "QUY TRÌNH ĐANG ÁP DỤNG (hướng dẫn nội bộ cho bạn, không đọc cho khách):" + chr(10))


def build_request(state: AgentState, context: LLMContext,
                  skill_context: str | None = None) -> list[dict]:
    """The provider-shaped message list for one orchestrator step.

    ``skill_context`` is the rendered procedure for this turn, or None. Defaulting to
    None keeps every existing caller -- and every run with skills off -- producing the
    same request it produced before.
    """
    identity = state["identity"]
    # Private turns do not exist for an unresolved speaker. Filtered before the budget sees
    # them, so a trim can never be what decides whether a private message was shown.
    allowed = [message for message in state["messages"] if identity["status"] == "resolved"
               or message.additional_kwargs.get("visibility") != "private"]
    # Keep whole history blocks within budget, with superseded prices withheld.
    # The checkpoint keeps the full history; this narrows one request.
    plan = build_context(allowed, state)
    # The turn contract sits just before the data block, which stays the last message.
    note = turn_contract(state, context)
    history = [
        SystemMessage(content=CHAT_SYSTEM_PROMPT), *plan.messages,
        *([SystemMessage(content=note)] if note else []),
        SystemMessage(content=DATA_BLOCK_HEADER + json.dumps(
            application_data(state, plan), ensure_ascii=False)),
    ]
    if skill_context:
        # After the data block, so the procedure is read against the evidence rather
        # than before it, and separate from the brief and the policy context: those
        # carry what is known, this carries what to do, and mixing them would make the
        # budgets meaningless. (The final-continuation note is already one of the
        # situational notes above, so it is not appended a second time here.)
        history.append(SystemMessage(content=SKILL_BLOCK_HEADER + skill_context))
    return convert_to_openai_messages(_repair_invalid_tool_calls(history))
