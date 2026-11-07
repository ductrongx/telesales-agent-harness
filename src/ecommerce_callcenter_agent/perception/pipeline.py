"""Select turn context and run perception without a LangGraph runtime."""
from langchain_core.messages import BaseMessage, HumanMessage

from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
from ecommerce_callcenter_agent.perception.perceive import perceive


async def run_pipeline(messages: list[BaseMessage], turn_id: str, call_date: str,
                       *, client, model: str = "fast") -> PerceptionResult:
    current = [m for m in messages if isinstance(m, HumanMessage)
               and m.additional_kwargs.get("turn_id") == turn_id]
    if len(current) != 1 or not isinstance(current[0].content, str):
        raise ValueError("Expected exactly one customer message for the current turn")
    recent = [m for m in messages if m.id != current[0].id
              and m.additional_kwargs.get("visibility") != "private"]
    return await perceive(current[0].content, recent, turn_id, call_date,
                          client=client, model=model)
