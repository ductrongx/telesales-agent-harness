"""Build the text chat graph. Add other nodes here when implemented."""
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import get_runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.plan import plan_node
from ecommerce_callcenter_agent.agent.nodes.perceive import perceive_node
from ecommerce_callcenter_agent.agent.nodes.identity import identity_node
from ecommerce_callcenter_agent.agent.state import AgentState


def _next_node(target: str):
    def route(state):
        guard = get_runtime().context.owner_guard
        return target if guard is None or guard() else END
    return route


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    graph = StateGraph(AgentState, context_schema=LLMContext)
    graph.add_node("perceive", perceive_node)
    graph.add_node("identity", identity_node)
    graph.add_node("plan", plan_node)
    graph.add_conditional_edges(START, lambda s: "perceive" if s["owner"] == "agent" else END)
    graph.add_conditional_edges("perceive", _next_node("identity"))
    graph.add_conditional_edges("identity", _next_node("plan"))
    graph.add_edge("plan", END)
    return graph.compile(checkpointer=checkpointer)
