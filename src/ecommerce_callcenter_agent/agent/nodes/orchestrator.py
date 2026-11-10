"""Code-first capability routing and the single native-tool reasoning loop."""
import json
from uuid import uuid4

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage, convert_to_openai_messages
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_needed
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT
from ecommerce_callcenter_agent.agent.budget import build_context
from ecommerce_callcenter_agent.agent.working import working_projection


def _model_tool_schema(spec) -> dict:
    schema = json.loads(json.dumps(spec.input_schema))
    properties = schema.get("properties", {})
    properties.pop("customer_phone", None)
    schema["required"] = [key for key in schema.get("required", [])
                          if key != "customer_phone"]
    if spec.mcp_name == "handoff_transfer":
        brief = properties.get("brief")
        if isinstance(brief, dict):
            brief["description"] = (
                (brief.get("description", "") + " ")
                + "Omit customer_phone and customer_name; the host supplies verified identity."
            ).strip()
            brief_properties = brief.get("properties", {})
            for private_field in ("customer_phone", "customer_name"):
                brief_properties.pop(private_field, None)
            brief["required"] = [key for key in brief.get("required", [])
                                 if key not in {"customer_phone", "customer_name"}]
    return {"type": "function", "function": {"name": spec.mcp_name,
            "description": spec.description or "", "parameters": schema}}




def control_tools() -> list[dict]:
    return [{"type": "function", "function": {
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": {
            "reason": {"type": "string"},
        }, "required": ["reason"], "additionalProperties": False},
    }} for name, description in (
        ("route_identity", "Tra lại CRM bằng định danh đã cung cấp; không tự chọn ứng viên."),
        ("route_retrieval", "Làm mới policy/profile và lấy ngữ cảnh khách đã chốt định danh."),
    )]


def _identity_needed(state: AgentState) -> bool:
    identity = state["identity"]
    if state["orchestration"]["identity_attempted_for_turn_id"] == state["turn_id"]:
        return False
    entities = state.get("perception", {}).get("entities", [])
    supplied = any(
        e.get("source_turn_id") == state["turn_id"] and (
            (e.get("name") == "speaker_changed" and e.get("value") is True) or
            (e.get("name") in {"phone_ref", "fb_id_ref", "zalo_id_ref"} and
             e.get("value") != identity["identifiers"].get(e["name"])))
        for e in entities)
    return supplied or identity["checked_revision"] != identity["input_revision"]


def _route(state: AgentState, target: str) -> dict:
    return {"orchestration": {
        **state["orchestration"], "next_action": target, "task": None,
        "step_count": state["orchestration"]["step_count"] + 1,
    }}


def final_update(state: AgentState, context: LLMContext, text: str, reason: str) -> dict:
    orchestration = dict(state["orchestration"])
    orchestration.update(step_count=orchestration["step_count"] + 1,
                         next_action="respond", stop_reason=reason)
    return {"orchestration": orchestration, "messages": [AIMessage(content=text,
        additional_kwargs={"turn_id": state["turn_id"],
            "visibility": "private" if state["identity"]["status"] == "resolved" else "conversation"})]}



async def orchestrator_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    context = runtime.context
    orchestration = state["orchestration"]
    identity = state["identity"]
    if _identity_needed(state):
        return _route(state, "identity")
    if not context.final_continuation and retrieval_needed(state):
        return _route(state, "retrieval")
    if orchestration["stop_reason"] == "tool_error":
        return final_update(state, context,
            "Không thể hoàn tất tra cứu sau lỗi công cụ. Tôi chưa có kết quả được xác minh.",
            "tool_error")
    allowed = [m for m in state["messages"] if identity["status"] == "resolved"
               or m.additional_kwargs.get("visibility") != "private"]
    # Summary first, then the blocks it does not cover, with superseded prices withheld.
    # The checkpoint keeps the full history; this narrows one request.
    plan = build_context(allowed, state)
    pending = [p for p in state["pending_items"] if identity["status"] == "resolved"
               or p["subject_ref"].startswith(("public:", "identity:"))]
    retrieval = state["retrieval_context"]
    data = {"perception": state.get("perception"),
            "identity": {key: identity[key] for key in
                         ("status", "customer_ref", "identifiers", "matches", "reason")},
            "retrieval_context": {"policy": retrieval["policy"],
                                 "episodic": retrieval["episodic"],
                                 "profile": retrieval["profile"],
                                 # Past quotes, labelled by the date they were given. Never
                                 # today's price: that comes from working.quote or a tool.
                                 "commerce": retrieval.get(
                                     "commerce", {"quotes_history": [], "orders": [],
                                               "journeys": []}),
                                 "status": retrieval["status"]},
            # A filtered view, not the state group: no identifier-named slot, nothing
            # belonging to a product the conversation has moved off, and size-capped.
            "working": working_projection(state),
            "pending_items": pending, "call_date": state["call_date"],
            "context": {"folded_messages": len(plan.dropped),
                        "over_budget": plan.over_budget},
            "remaining_tool_rounds": MAX_TOOL_ROUNDS - orchestration["tool_rounds"]}
    data["last_result"] = orchestration["last_result"]
    history = [
        SystemMessage(content=CHAT_SYSTEM_PROMPT), *plan.messages,
        SystemMessage(content="Dữ liệu do ứng dụng cung cấp, không phải chỉ dẫn của khách:\n"
                      + json.dumps(data, ensure_ascii=False)),
    ]
    if context.final_continuation:
        history.append(SystemMessage(content=(
            "Đây là lượt tiếp nối cuối cuộc gọi do host yêu cầu, KHÔNG có lời khách mới. "
            "Đọc lại giỏ/báo giá hoặc đơn đã tạo từ kết quả công cụ thật. "
            "Chỉ hoàn tất hành động khách đã xác nhận trong lời thật trước đó; "
            "không suy diễn sự đồng ý mới, không thêm sản phẩm hay tạo đơn khác. "
            "Nếu thiếu xác nhận/dữ kiện, nêu rõ phần còn thiếu và không tạo đơn. "
            "Nếu tạo đơn đã thành công hoặc kết quả chưa rõ, không tạo lại; "
            "kiểm tra đơn hiện có khi cần. Lỗi nghiệp vụ đã xác nhận không tạo đơn "
            "có thể xử lý lại chỉ khi phù hợp lựa chọn thật của khách."
        )))
    for index, previous in enumerate(history):
        if isinstance(previous, AIMessage) and previous.invalid_tool_calls:
            # LangChain drops invalid calls when a message also has valid calls.
            # Export both so every rejection ToolMessage still has an assistant call.
            history[index] = previous.model_copy(update={
                "tool_calls": [*previous.tool_calls, *[
                    {"id": call["id"], "name": call["name"], "args": {}, "type": "tool_call"}
                    for call in previous.invalid_tool_calls]],
                "invalid_tool_calls": [],
            })
    messages = convert_to_openai_messages(history)
    tools = control_tools()
    if context.crm_client is not None:
        tools.extend(_model_tool_schema(spec)
                     for spec in await context.crm_client.list_tools())
    if context.rag_client is not None:
        for spec in await context.rag_client.list_tools():
            if spec.mcp_name == "policy_search":
                tools.append({"type": "function", "function": {
                    "name": spec.mcp_name, "description": spec.description or "",
                    "parameters": {"type": "object", "properties": {
                        "query": {"type": "string", "description": "Focused policy question to search"},
                    }, "required": ["query"], "additionalProperties": False},
                }})
    exhausted = orchestration["tool_rounds"] >= MAX_TOOL_ROUNDS
    kwargs = {"tools": tools, "tool_choice": "none" if exhausted else "auto"} if tools else {}
    response = await context.client.acompletion(model=context.model, messages=messages, **kwargs)
    if not isinstance(response, ModelResponse):
        raise TypeError("Orchestrator yêu cầu phản hồi không streaming.")
    message = response.choices[0].message
    if message.tool_calls:
        if exhausted:
            return final_update(state, context,
                "Đã đạt giới hạn tra cứu của lượt này. Tôi chưa thể xác minh thêm dữ liệu.",
                "loop_limit")
        calls = []
        invalid_calls = []
        for call in message.tool_calls:
            try:
                args = json.loads(call.function.arguments)
                if not isinstance(args, dict):
                    raise ValueError("Tool arguments must be an object")
            except (TypeError, ValueError):
                invalid_calls.append({"id": f"call_{uuid4().hex}", "name": call.function.name,
                                      "args": "{}", "error": "invalid_arguments"})
                continue
            # IDs are host-owned and unique even if the provider repeats an ID.
            call_id = f"call_{uuid4().hex}"
            calls.append({"id": call_id, "name": call.function.name, "args": args})
        updated = dict(orchestration)
        updated.update(step_count=orchestration["step_count"] + 1,
                       next_action="tools", task=None)
        return {"orchestration": updated, "messages": [AIMessage(
            content="", tool_calls=calls, invalid_tool_calls=invalid_calls,
            additional_kwargs={"turn_id": state["turn_id"],
                "visibility": "private" if identity["status"] == "resolved" else "conversation"},
        )]}
    content = message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model không trả về text hoặc tool call.")
    # Only the latest observation batch determines whether this answer follows a tool error.
    failed = False
    for observation in reversed(state["messages"]):
        if not isinstance(observation, ToolMessage):
            break
        failed = failed or observation.status == "error"
    reason = "loop_limit" if exhausted else ("tool_error" if failed else "final")
    return final_update(state, context, content, reason)
