"""Code-first orchestration with native tool calls and stateful capability nodes."""
import time
from inspect import signature
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime, get_runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.brief import brief_node
from ecommerce_callcenter_agent.agent.nodes.dispatch import dispatch_node, capability_result_node
from ecommerce_callcenter_agent.agent.nodes.identity import identity_node
from ecommerce_callcenter_agent.agent.nodes.observe import observe_node
from ecommerce_callcenter_agent.agent.nodes.agent import agent_node
from ecommerce_callcenter_agent.agent.nodes.orchestrator import orchestrator_node
from ecommerce_callcenter_agent.agent.nodes.respond import respond_node
from ecommerce_callcenter_agent.agent.nodes.stage import stage_node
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
    # The controller only routes: to a gate, to the host's own tool calls, or to the agent.
    return {"identity": "identity", "retrieval": "retrieval",
            "tools": "dispatch", "agent": "agent", "respond": "respond"}.get(action, END)


def _after_agent(state: AgentState):
    """The model step ends in tool calls or the final answer; nothing else."""
    if not _active(state):
        return END
    return {"tools": "dispatch", "respond": "respond"}.get(
        state["orchestration"]["next_action"], END)


def _after_dispatch(state: AgentState):
    if not _active(state):
        return END
    orchestration = state["orchestration"]
    if orchestration["tool_outcomes"]:
        return "observe"
    return {"identity": "identity", "retrieval": "retrieval"}.get(
        orchestration["next_action"], "tool")


def _after_capability_result(state: AgentState):
    # Pair control results even if ownership changed while the capability ran.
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
        from ecommerce_callcenter_agent.agent import timeline

        began = time.perf_counter()
        try:
            update = await node(state, runtime) if accepts_runtime else await node(state)
        finally:
            timeline.record("node", began=began, name=name)
        return check_result(update, context)

    return run


def _copilot_after_dispatch(state: AgentState):
    """As ``_after_dispatch``, but a commerce batch goes through ``confirm`` first."""
    target = _after_dispatch(state)
    return "confirm" if target == "tool" else target


def _after_confirm(state: AgentState):
    # A refused batch is already paired with outcomes: settle it like any tool result.
    if state["orchestration"]["tool_outcomes"]:
        return "observe"
    return "tool" if _active(state) else END


def build_graph(checkpointer: BaseCheckpointSaver, *, copilot: bool = False) -> CompiledStateGraph:
    """The turn graph. ``copilot=True`` adds ``confirm`` before ``tool`` (C.6); default unchanged."""
    graph = StateGraph(AgentState, context_schema=LLMContext)
    for name, node in (("orchestrator", orchestrator_node), ("agent", agent_node),
                       ("identity", identity_node), ("retrieval", retrieval_node),
                       ("dispatch", dispatch_node),
                       ("capability_result", capability_result_node),
                       ("tool", tool_node), ("observe", observe_node), ("respond", respond_node),
                       ("working", working_node), ("quote", quote_node),
                       ("stage", stage_node),
                       ("brief", brief_node)):
        graph.add_node(name, _guarded_node(name, node))
    graph.add_conditional_edges(START, _next_node("working"))
    graph.add_conditional_edges("working", _next_node("stage"))
    graph.add_conditional_edges("stage", _next_node("orchestrator"))
    graph.add_conditional_edges("orchestrator", _after_orchestrator)
    graph.add_conditional_edges("agent", _after_agent)
    if copilot:
        from ecommerce_callcenter_agent.agent.copilot import confirm_node

        graph.add_node("confirm", _guarded_node("confirm", confirm_node))
        graph.add_conditional_edges("dispatch", _copilot_after_dispatch)
        graph.add_conditional_edges("confirm", _after_confirm)
    else:
        graph.add_conditional_edges("dispatch", _after_dispatch)
    graph.add_edge("identity", "capability_result")
    # Compact what retrieval just loaded before the orchestrator can ask for a prompt.
    graph.add_edge("retrieval", "brief")
    graph.add_edge("brief", "capability_result")
    graph.add_conditional_edges("capability_result", _after_capability_result)
    # Between tool and observe: observe clears the outcomes a quote has to be read from.
    graph.add_conditional_edges("tool", _next_node("quote"))
    graph.add_conditional_edges("quote", _next_node("observe"))
    graph.add_conditional_edges("observe", _next_node("orchestrator"))
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)
