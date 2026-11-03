"""Working nodes — what this turn said, and what commerce actually answered.

``working_node`` runs between perceive and orchestrator: perception has to have produced the
turn's entities, and the orchestrator has to see the result in the prompt it builds.

``quote_node`` runs between tool and observe, and the order is the whole reason it is a
separate node. ``observe`` clears ``tool_outcomes`` once it has published the tool messages,
and the outcome is the only place the pricing arguments survive -- the payload echoes the sku
but not the business date the price was quoted for. Reading after observe would leave
``quoted_on`` to be guessed.

Neither node calls a model or touches ``orchestration``, so neither can change routing or
consume a tool round.
"""
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.working import capture_quote, observe_slots


async def working_node(state: AgentState) -> dict:
    return observe_slots(state)


async def quote_node(state: AgentState) -> dict:
    return capture_quote(state)
