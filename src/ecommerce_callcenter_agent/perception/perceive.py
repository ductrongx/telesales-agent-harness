"""One public entrypoint for clean -> extract -> validate; no state mutation."""
from langchain_core.messages import BaseMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from ecommerce_callcenter_agent.perception.pipeline import prepare_and_perceive


async def perceive(text: str, recent_context: list[BaseMessage], turn_id: str,
                   call_date: str, *, client=None, model: str = "fast") -> PerceptionResult:
    if client is None:
        from langgraph.runtime import get_runtime
        context = get_runtime().context
        if context is None:
            raise RuntimeError("Bind the shared LLMClient before calling Perceive")
        client, model = context.client, context.model
    from ecommerce_callcenter_agent.perception.pipeline import _recent_turn_context
    return (await prepare_and_perceive(text, turn_id, call_date, source="chat",
            recent_context=_recent_turn_context(recent_context, turn_id),
            client=client, model=model, vault=PIIVault())).perception
