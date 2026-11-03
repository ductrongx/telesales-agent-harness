"""Summarise node — fold the oldest complete blocks before anything is trimmed.

Runs between working and orchestrator, so the fold is recorded before the orchestrator builds
a prompt from it. A summary written after a trim would summarise what is already gone.

Failure is not an error here. If the model is unavailable, returns an unusable summary, or
invents a number, the node records why and changes nothing else: the history stays whole and
the orchestrator keeps sending it, over budget and honest, rather than dropping turns nothing
preserved. The one thing it must never do is mark blocks as covered without a summary that
passed validation.
"""
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.budget import (
    SUMMARY_PROMPT, summary_plan, summary_rejection,
)
from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState


async def summarise_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    meta = state.get("summary_meta") or {}
    plan = summary_plan(state["messages"], meta.get("covers") or [])
    if not plan.foldable:
        return {}
    try:
        response = await runtime.context.client.acompletion(
            model=runtime.context.model,
            messages=[{"role": "system", "content": SUMMARY_PROMPT},
                      {"role": "user", "content": plan.source_text}])
        text = (response.choices[0].message.content or "").strip()
    except Exception as error:  # noqa: BLE001 - losing a fold must not lose the turn
        return _failed(state, f"summary_call_failed:{type(error).__name__}")
    reason = summary_rejection(text, plan)
    if reason is not None:
        return _failed(state, reason)
    return {
        "conversation_summary": text,
        "summary_meta": {
            # The source range. Without it a later fold would restate this one, and the
            # context builder would have no way to tell which blocks it may leave out.
            "covers": [*(meta.get("covers") or []), *plan.covers],
            "updated_at_turn_id": state["turn_id"], "status": "current",
        },
    }


def _failed(state: AgentState, reason: str) -> dict:
    """Record the failure and nothing else: no blocks become covered."""
    meta = state.get("summary_meta") or {}
    return {"summary_meta": {
        "covers": list(meta.get("covers") or []),
        "updated_at_turn_id": state["turn_id"], "status": "failed", "reason": reason,
    }}
