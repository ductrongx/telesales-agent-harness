"""The stage node: decide this turn's stage from the customer's words, before the loop.

Never load-bearing. A failure here returns nothing and the turn runs as if there were no
stage at all, because a hint about where the call is must not be able to fail the call.
"""
import logging

from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.stage import (
    decision_from_state, next_stage_pre, signals_from_state, stage_mode, with_resume,
)
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.memory import capture_trace

_log = logging.getLogger(__name__)


async def stage_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    if stage_mode() == "off":
        return {}
    try:
        context = runtime.context
        previous = decision_from_state(state)
        signals = signals_from_state(
            state, continuation=bool(context and context.final_continuation))
        if not signals.first_turn:
            previous = with_resume(previous, state)
        decision = next_stage_pre(previous, signals)
        capture_trace.record("stage", turn_id=state["turn_id"], phase="pre",
                             before=previous.stage, after=decision.stage, rule=decision.rule,
                             flags=sorted(decision.flags))
        return {"stage": decision.stage, "stage_flags": sorted(decision.flags),
                "resume_stage": decision.resume_stage,
                "stage_history": [*(state.get("stage_history") or []),
                                  {"turn_id": state["turn_id"], "phase": "pre",
                                   "from": previous.stage, "to": decision.stage,
                                   "rule": decision.rule}]}
    except Exception as error:  # noqa: BLE001 - the stage must never fail a turn
        _log.warning("stage failed: %s", type(error).__name__)
        return {}
