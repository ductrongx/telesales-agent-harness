"""Working nodes — what this turn said, and what commerce actually answered."""
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.working import capture_quote, observe_slots


async def working_node(state: AgentState) -> dict:
    return observe_slots(state)


async def quote_node(state: AgentState) -> dict:
    return capture_quote(state)
