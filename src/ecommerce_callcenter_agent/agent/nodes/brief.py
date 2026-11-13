"""Compact the loaded memory into one budgeted brief, once per turn.

This node took over the slot the summarise node used to hold, but not its position. The old
node ran before the orchestrator, which is before ``retrieval`` has loaded anything: a brief
built there would always be empty. It runs here instead, on the edge out of ``retrieval``,
where the groups it composes have just been written.

Computing it in a node rather than while building each prompt is the point. The orchestrator
is a loop -- up to ``MAX_TOOL_ROUNDS`` passes in one turn -- and the brief does not change
between them, because nothing inside that loop reloads memory. Doing it here means the work
happens once, the result is checkpointed, and what the model was told about this customer
can be read back from state afterwards rather than re-derived.
"""
from ecommerce_callcenter_agent.agent.brief import compact_call_brief
from ecommerce_callcenter_agent.agent.state import AgentState


async def brief_node(state: AgentState) -> dict:
    """Recompose the brief from what retrieval just loaded. No I/O, no model call."""
    return {"call_brief": compact_call_brief(state)}
