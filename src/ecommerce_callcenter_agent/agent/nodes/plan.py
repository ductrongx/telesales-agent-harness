"""Text-only plan node: call the LLM and append its reply for now."""
from dataclasses import dataclass

from langchain_core.messages import AIMessage, SystemMessage, convert_to_openai_messages
from langgraph.runtime import Runtime
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT


@dataclass
class LLMContext:
    client: LLMClient
    model: str = "fast"


async def plan_node(
    state: AgentState, runtime: Runtime[LLMContext],
) -> dict[str, list[AIMessage]]:
    messages = convert_to_openai_messages([
        SystemMessage(content=CHAT_SYSTEM_PROMPT), *state["messages"],
    ])
    response = await runtime.context.client.acompletion(
        model=runtime.context.model, messages=messages,
    )
    if not isinstance(response, ModelResponse):
        raise TypeError("Node plan yêu cầu phản hồi không streaming.")
    content = response.choices[0].message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Model không trả về phản hồi text.")
    return {"messages": [AIMessage(content=content)]}
