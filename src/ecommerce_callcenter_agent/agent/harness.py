"""Code-first orchestration with native tool calls and stateful capability nodes."""
from inspect import signature
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime, get_runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.dispatch import dispatch_node, capability_result_node
from ecommerce_callcenter_agent.agent.nodes.handoff import handoff_node
from ecommerce_callcenter_agent.agent.nodes.identity import identity_node
from ecommerce_callcenter_agent.agent.nodes.observe import observe_node
from ecommerce_callcenter_agent.agent.nodes.orchestrator import orchestrator_node
from ecommerce_callcenter_agent.agent.nodes.perceive import perceive_node
from ecommerce_callcenter_agent.agent.nodes.respond import respond_node
from ecommerce_callcenter_agent.agent.nodes.summarise import summarise_node
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_node
from ecommerce_callcenter_agent.agent.nodes.tool import tool_node
from ecommerce_callcenter_agent.agent.nodes.working import quote_node, working_node
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.guardrails.action import execution_allowed, remaining_time
from ecommerce_callcenter_agent.guardrails.result import check_result


def _active(state: AgentState) -> bool:
    runtime = get_runtime()
    return execution_allowed(state, runtime.context if runtime else None)


def _next_node(target: str):
    return lambda state: target if _active(state) else END


def _after_orchestrator(state: AgentState):
    if not _active(state):
        return END
    action = state["orchestration"]["next_action"]
    return {"identity": "identity", "retrieval": "retrieval", "handoff": "handoff",
            "tools": "dispatch", "respond": "respond"}.get(action, END)


def _after_dispatch(state: AgentState):
    if not _active(state):
        return END
    orchestration = state["orchestration"]
    if orchestration["tool_outcomes"]:
        return "observe"
    return {"identity": "identity", "retrieval": "retrieval", "handoff": "handoff"}.get(
        orchestration["next_action"], "tool")


def _after_capability_result(state: AgentState):
    # Pair an issued control call even when handoff just transferred ownership.
    if state["orchestration"]["tool_outcomes"]:
        return "observe"
    return "orchestrator" if _active(state) else END


def _guarded_node(name: str, node):
    accepts_runtime = "runtime" in signature(node).parameters

    async def run(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
        context = runtime.context
        if context is None:
            raise RuntimeError("Graph execution requires turn context")
        # Settlement must still pair calls issued before an ownership change.
        if name not in {"observe", "capability_result"}:
            if not execution_allowed(state, context):
                return {}
            remaining_time(context)
        update = await node(state, runtime) if accepts_runtime else await node(state)
        return check_result(update, context)

    return run


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    graph = StateGraph(AgentState, context_schema=LLMContext)
    for name, node in (("perceive", perceive_node), ("orchestrator", orchestrator_node),
                       ("identity", identity_node), ("retrieval", retrieval_node),
                       ("handoff", handoff_node), ("dispatch", dispatch_node),
                       ("capability_result", capability_result_node),
                       ("tool", tool_node), ("observe", observe_node), ("respond", respond_node),
                       ("working", working_node), ("quote", quote_node),
                       ("summarise", summarise_node)):
        graph.add_node(name, _guarded_node(name, node))
    graph.add_conditional_edges(START, _next_node("perceive"))
    graph.add_conditional_edges("perceive", _next_node("working"))
    # Fold before the orchestrator builds a prompt: a summary written after a trim
    # summarises what is already gone.
    graph.add_conditional_edges("working", _next_node("summarise"))
    graph.add_conditional_edges("summarise", _next_node("orchestrator"))
    graph.add_conditional_edges("orchestrator", _after_orchestrator)
    graph.add_conditional_edges("dispatch", _after_dispatch)
    for name in ("identity", "retrieval", "handoff"):
        graph.add_edge(name, "capability_result")
    graph.add_conditional_edges("capability_result", _after_capability_result)
    # Between tool and observe: observe clears the outcomes a quote has to be read from.
    graph.add_conditional_edges("tool", _next_node("quote"))
    graph.add_conditional_edges("quote", _next_node("observe"))
    graph.add_conditional_edges("observe", _next_node("orchestrator"))
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)
