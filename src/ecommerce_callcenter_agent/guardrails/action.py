"""Execution admission and existing control/tool authorization rules."""
import asyncio
from dataclasses import dataclass

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.tools.mcp_client import TRUSTED_ARGS

MAX_TOOL_ROUNDS = 4
CONTROL_ROUTES = {
    "route_identity": "identity",
    "route_retrieval": "retrieval",
    "route_handoff": "handoff",
}


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    code: str | None = None


def execution_allowed(state: AgentState, context: LLMContext | None) -> bool:
    return (context is not None and state["owner"] == "agent" and
            (context.owner_guard is None or context.owner_guard()))


def remaining_time(context: LLMContext) -> float | None:
    remaining = context.deadline - asyncio.get_running_loop().time() if context.deadline else None
    if remaining is not None and remaining <= 0:
        raise TimeoutError("Turn deadline exceeded")
    return remaining


def check_control_batch(calls: list, invalid: list) -> GuardDecision:
    controls = [call for call in calls if call["name"] in CONTROL_ROUTES]
    if not controls and not any(call["name"] in CONTROL_ROUTES for call in invalid):
        return GuardDecision(True)
    if len(calls) == 1 and not invalid and len(controls) == 1:
        args = calls[0]["args"]
        if set(args) == {"reason"} and isinstance(args["reason"], str) and args["reason"].strip():
            return GuardDecision(True)
    return GuardDecision(False, "invalid_control_batch")


def check_tool_call(call: dict, specs: dict) -> GuardDecision:
    code = call.get("error")
    if call["name"] not in specs:
        code = "tool_not_allowed"
    elif isinstance(call["args"], dict) and TRUSTED_ARGS.intersection(call["args"]):
        code = "trusted_argument_requires_context"
    return GuardDecision(code is None, code)
