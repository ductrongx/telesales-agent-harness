"""Perceive node — task #4, owner: PhuongThao-2005.

Interface: async perceive_node(state: AgentState) -> dict[str, object].
After the harness owner gate, select the current tokenized customer message and
relevant recent context. Delegate chat cleaning/extraction to perception.perceive,
validate PerceptionResult, and return only its serialized perception update.
Do not mutate state, append the customer message again, or perform identity lookup.
Audio/ASR is outside the current task.
"""
from langchain_core.messages import HumanMessage
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.perception.perceive import perceive


async def perceive_node(state: AgentState) -> dict[str, object]:
    context = get_runtime().context
    current = [m for m in state["messages"] if isinstance(m, HumanMessage)
               and m.additional_kwargs.get("turn_id") == state["turn_id"]]
    if len(current) != 1 or not isinstance(current[0].content, str):
        raise ValueError("Expected exactly one customer message for the current turn")
    recent = [m for m in state["messages"] if m.id != current[0].id
              and m.additional_kwargs.get("visibility") != "private"]
    result = await perceive(current[0].content, recent, state["turn_id"], state["call_date"],
                            client=context.client, model=context.model)
    orchestration = dict(state["orchestration"])
    orchestration.update(step_count=orchestration["step_count"] + 1, next_action=None)
    return {"perception": result.model_dump(mode="json"), "orchestration": orchestration}
