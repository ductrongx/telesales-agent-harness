"""Working node — records what this turn said into session slots.

Runs between perceive and orchestrator: perception has to have produced this turn's entities,
and the orchestrator has to see the result in the prompt it builds. It makes no model call and
touches no orchestration field, so it cannot change routing or consume a tool round.
"""
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.working import observe_slots


async def working_node(state: AgentState) -> dict:
    return observe_slots(state)
