"""Working nodes — what this turn said, and what commerce actually answered."""
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn
from ecommerce_callcenter_agent.agent.working import capture_quote, observe_slots


async def working_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    patch = observe_slots(state)
    continuation = bool(runtime.context and runtime.context.final_continuation)
    patch["turn"] = classify_turn({**state, **patch}, continuation=continuation)
    return patch


async def quote_node(state: AgentState) -> dict:
    return capture_quote(state)
