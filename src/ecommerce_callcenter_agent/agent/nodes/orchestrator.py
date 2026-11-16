"""Code-first capability routing and the single native-tool reasoning loop."""
import json
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.guardrails.action import MAX_TOOL_ROUNDS
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_needed
from ecommerce_callcenter_agent.agent.request import build_request
from ecommerce_callcenter_agent.skills import runtime as skill_runtime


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
    description = spec.description or ""
    if spec.mcp_name == "order_create":
        description += (
            " For exactly one product SKU, use the single-item fields sku, qty, and "
            "price_vnd; use lines only when the order contains multiple product lines."
        )
    return {"type": "function", "function": {"name": spec.mcp_name,
            "description": description, "parameters": schema}}




def control_tools() -> list[dict]:
    return [{"type": "function", "function": {
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": {
            "reason": {"type": "string"},
        }, "required": ["reason"], "additionalProperties": False},
    }} for name, description in (
        ("route_identity", "Tra lại CRM bằng định danh đã cung cấp; không tự chọn ứng viên."),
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



def exemplar_query(state: AgentState) -> str:
    """Keep retrieval anchored to the current customer turn across tool rounds."""
    for message in reversed(state["messages"]):
        if (isinstance(message, HumanMessage)
                and message.additional_kwargs.get("turn_id") == state["turn_id"]):
            return message.content if isinstance(message.content, str) else ""
    return ""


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
    # Position 1 of the harness: the procedure this turn calls for, decided from state
    # before the prompt is built. In shadow mode the answer is only recorded -- the
    # prompt below is byte-for-byte what it was with skills off -- and S3 is what turns
    # a selection into content. Called here rather than in a node of its own so the
    # thing being measured and the thing that will be used are one code path.
    # One call per mode, and the same call site for all three. In off and shadow this
    # returns None and the request below is byte-for-byte what it always was; in active
    # it is the rendered workflow. Selection, rendering and recording happen together so
    # the trace cannot claim a decision the request did not carry.
    skill_context = skill_runtime.turn_context(state, model=context.model)
    messages = build_request(state, context, skill_context)
    if context.improvement_service is not None:
        exemplar_block, exemplar_ids = context.improvement_service.retrieve_for_turn(
            exemplar_query(state))
        context.used_exemplar_ids[:] = exemplar_ids
        if exemplar_block:
            messages.insert(1, {"role": "system", "content": exemplar_block})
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
