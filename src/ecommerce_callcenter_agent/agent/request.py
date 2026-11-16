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

from langchain_core.messages import AIMessage, SystemMessage, convert_to_openai_messages

from ecommerce_callcenter_agent.agent.brief import compact_call_brief, prompt_brief
from ecommerce_callcenter_agent.agent.budget import build_context
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_projection
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.working import working_projection
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT

#: Appended when the host asks for a closing turn with no new customer utterance.
FINAL_CONTINUATION_PROMPT = (
    "Đây là lượt tiếp nối cuối cuộc gọi do host yêu cầu, KHÔNG có lời khách mới. "
    "Đọc lại giỏ/báo giá hoặc đơn đã tạo từ kết quả công cụ thật. "
    "Chỉ hoàn tất hành động khách đã xác nhận trong lời thật trước đó; "
    "không suy diễn sự đồng ý mới, không thêm sản phẩm hay tạo đơn khác. "
    "Nếu thiếu xác nhận/dữ kiện, nêu rõ phần còn thiếu và không tạo đơn. "
    "Nếu tạo đơn đã thành công hoặc kết quả chưa rõ, không tạo lại; "
    "kiểm tra đơn hiện có khi cần. Lỗi nghiệp vụ đã xác nhận không tạo đơn "
    "có thể xử lý lại chỉ khi phù hợp lựa chọn thật của khách."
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
        "perception": state.get("perception"),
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
    }
    return data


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
    # Summary first, then the blocks it does not cover, with superseded prices withheld.
    # The checkpoint keeps the full history; this narrows one request.
    plan = build_context(allowed, state)
    history = [
        SystemMessage(content=CHAT_SYSTEM_PROMPT), *plan.messages,
        SystemMessage(content=DATA_BLOCK_HEADER + json.dumps(
            application_data(state, plan), ensure_ascii=False)),
    ]
    if skill_context:
        # After the data block, so the procedure is read against the evidence rather
        # than before it, and separate from the brief and the policy context: those
        # carry what is known, this carries what to do, and mixing them would make the
        # budgets meaningless.
        history.append(SystemMessage(content=SKILL_BLOCK_HEADER + skill_context))
    if context.final_continuation:
        history.append(SystemMessage(content=FINAL_CONTINUATION_PROMPT))
    return convert_to_openai_messages(_repair_invalid_tool_calls(history))
