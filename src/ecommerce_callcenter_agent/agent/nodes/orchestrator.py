"""The controller: routes a turn through its gates, in code, and never calls the model.

Every pass of the turn comes back here (after identity, retrieval, a tool round). The
controller looks at state and picks the next node: identity, retrieval, the host's own reads
(prefetch), a transfer the playbook requires, or ``agent``, the node that holds the model
call. Nothing in this module builds a prompt or talks to a provider.
"""
import asyncio
from uuid import uuid4

from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_needed
from ecommerce_callcenter_agent.agent.handoff_brief import build_required_brief
from ecommerce_callcenter_agent.agent.handoff_rules import handoff_sent
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.agent.turn_kind import classify_turn


def _required_transfer(state: AgentState, context: LLMContext) -> dict | None:
    """The ``handoff_transfer`` call the host makes this turn, or None.

    Only for a required verdict, only if nothing was sent in the session, and only once per
    turn: after a failed attempt the model explains instead of the host trying again.
    """
    if context.final_continuation or context.crm_client is None or handoff_sent(state):
        return None
    verdict = classify_turn(state)["handoff"]
    if verdict["verdict"] != "required":
        return None
    if any(isinstance(m, AIMessage) and m.additional_kwargs.get("origin") == "harness_handoff"
           and m.additional_kwargs.get("turn_id") == state["turn_id"] for m in state["messages"]):
        return None
    return {"id": f"call_{uuid4().hex}", "name": "handoff_transfer",
            "args": {"brief": build_required_brief(state, verdict)}}


def _identity_needed(state: AgentState) -> bool:
    identity = state["identity"]
    if state["orchestration"]["identity_attempted_for_turn_id"] == state["turn_id"]:
        return False
    entities = state.get("perception", {}).get("entities", [])
    supplied = any(
        e.get("source_turn_id") == state["turn_id"] and (
            (e.get("name") == "speaker_changed" and e.get("value") is True) or
            (e.get("name") in {"phone_ref", "fb_id_ref", "zalo_id_ref"} and
             e.get("value") != identity["identifiers"].get(e["name"])))
        for e in entities)
    # A shared number stays ambiguous until the caller says who they are. Re-entering the
    # node each turn costs no CRM call (the lookup is cached) and lets a name said in any
    # later turn select the caller, so what they say is remembered against them.
    return (supplied or identity["checked_revision"] != identity["input_revision"]
            or identity["status"] == "ambiguous")


def _route(state: AgentState, target: str) -> dict:
    return {"orchestration": {
        **state["orchestration"], "next_action": target, "task": None,
        "step_count": state["orchestration"]["step_count"] + 1,
    }}




async def orchestrator_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    """Pick the next node for this turn. Pure routing: no prompt, no model call.

    Order of the gates is fixed: identity, retrieval, prefetch, required transfer, then the
    agent. The model decides what to say and which tool to call; the host never acts for it,
    except for the two calls it owns (prefetched reads, a required transfer).
    """
    context = runtime.context
    now = asyncio.get_running_loop().time()
    if state["orchestration"].get("budget_started_at") is None:
        # Patched into ``state`` rather than into each return: every result below is built
        # from ``state["orchestration"]``, so the start time rides along on all of them.
        state = {**state, "orchestration": {**state["orchestration"], "budget_started_at": now}}
    orchestration = state["orchestration"]
    identity = state["identity"]
    if _identity_needed(state):
        return _route(state, "identity")
    if not context.final_continuation and retrieval_needed(state):
        return _route(state, "retrieval")
    # Reads the stage says this turn needs, made by the host before the model is asked.
    # A tool error is not answered here with a fixed sentence: the agent node calls the
    # model with tool_choice=none and the model explains it in the shop's voice.
    # Before the model's first pass only: once it has run a tool round it is fetching what it
    # needs itself, and a read issued after that only adds a step to the turn.
    model_started = orchestration.get("tool_rounds", 0) > 0
    prefetch = [] if context.final_continuation or model_started else prefetch_plan(state)
    if prefetch:
        # Only reads this deployment's commerce server offers: one it lacks would be refused
        # by the action guard and leave a refusal record for a call nobody asked for.
        offered = ({spec.mcp_name for spec in await context.crm_client.list_tools()}
                   if context.crm_client is not None else set())
        prefetch = [call for call in prefetch if call["name"] in offered]
    if prefetch:
        # The host's own reads, run through the same path as the model's tool calls. Marked
        # as prefetch so they are not counted against the model's tool rounds.
        return {"orchestration": {**orchestration, "prefetched": True, "next_action": "tools",
                                  "task": None, "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=prefetch, additional_kwargs={
                    "turn_id": state["turn_id"], "origin": "prefetch",
                    "visibility": "private" if identity["status"] == "resolved"
                    else "conversation"})]}
    transfer = _required_transfer(state, context)
    if transfer:
        # Design 11.5: when the playbook requires a transfer, the host makes it. The model is
        # not asked to remember to, and the reply it writes next is about the result.
        return {"orchestration": {**orchestration, "next_action": "tools", "task": None,
                                  "step_count": orchestration["step_count"] + 1},
                "messages": [AIMessage(content="", tool_calls=[transfer], additional_kwargs={
                    "turn_id": state["turn_id"], "origin": "harness_handoff",
                    "visibility": "private" if identity["status"] == "resolved"
                    else "conversation"})]}
    return _route(state, "agent")
