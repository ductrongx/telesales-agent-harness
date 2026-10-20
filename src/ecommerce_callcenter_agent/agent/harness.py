"""Build the text chat graph. Add other nodes here when implemented."""
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from ecommerce_callcenter_agent.agent.nodes.plan import LLMContext, plan_node
from ecommerce_callcenter_agent.agent.state import AgentState


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    graph = StateGraph(AgentState, context_schema=LLMContext)
    graph.add_node("plan", plan_node)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", END)
    return graph.compile(checkpointer=checkpointer)
