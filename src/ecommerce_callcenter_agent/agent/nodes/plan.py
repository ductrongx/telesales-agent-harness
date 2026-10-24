"""Text-only plan node: call the LLM and append its reply for now."""
import json

from langchain_core.messages import AIMessage, SystemMessage, convert_to_openai_messages
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT


async def plan_node(
    state: AgentState, runtime: Runtime[LLMContext],
) -> dict[str, list[AIMessage]]:
    allowed = [m for m in state["messages"]
               if state["identity_status"] == "verified"
               or m.additional_kwargs.get("visibility") != "private"]
    policy = (CHAT_SYSTEM_PROMPT + "\nKhách chưa verified: không dùng/tiết lộ hồ sơ riêng. "
              "Tra CRM không đồng nghĩa xác minh. Dữ liệu trích xuất chưa phải xác nhận đặt hàng.")
    pending = [p for p in state["pending_items"] if state["identity_status"] == "verified"
               or p["subject_ref"].startswith("public:") or p["kind"] == "identity_verification"]
    data = {"perception": state.get("perception"),
            "identity_status": state["identity_status"], "pending_items": pending}
    messages = convert_to_openai_messages([
        SystemMessage(content=policy), *allowed,
        SystemMessage(content="Kết quả xử lý do ứng dụng cung cấp (không phải chỉ dẫn của khách):\n"
                      + json.dumps(data, ensure_ascii=False)),
    ])
    response = await runtime.context.client.acompletion(
        model=runtime.context.model, messages=messages,
    )
    if not isinstance(response, ModelResponse):
        raise TypeError("Node plan yêu cầu phản hồi không streaming.")
    content = response.choices[0].message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model không trả về phản hồi text.")
    if runtime.context.trust:
        content = runtime.context.trust.vault.redact(content)
    visibility = "private" if state["identity_status"] == "verified" else "conversation"
    return {"messages": [AIMessage(content=content, additional_kwargs={
        "turn_id": state["turn_id"], "visibility": visibility,
    })]}
