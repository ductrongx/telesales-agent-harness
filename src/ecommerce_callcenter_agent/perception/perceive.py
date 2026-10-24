"""One public entrypoint for clean -> extract -> validate; no state mutation."""
from langchain_core.messages import BaseMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.perception.extract import extract
from ecommerce_callcenter_agent.perception.normalize import normalize


async def perceive(text: str, recent_context: list[BaseMessage], turn_id: str,
                   call_date: str, *, client=None, model: str = "fast") -> PerceptionResult:
    if client is None:
        from langgraph.runtime import get_runtime
        context = get_runtime().context
        if context is None:
            raise RuntimeError("Bind the shared LLMClient before calling Perceive")
        client, model = context.client, context.model
    return await extract(text, normalize(text), recent_context, turn_id, call_date,
                         client=client, model=model)
