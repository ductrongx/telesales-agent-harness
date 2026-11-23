"""Working nodes — what this turn said, and what commerce actually answered."""
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.turn_kind import (
    classify_turn, current_customer_message, previous_agent_reply,
)
from ecommerce_callcenter_agent.perception.intent import configured as intent_configured
from ecommerce_callcenter_agent.perception.intent import read_intent
from ecommerce_callcenter_agent.agent.working import (
    capture_quote, cart_from_slots, catalog_items, observe_slots, product_rows,
    resolution_index,
)


async def working_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    patch = observe_slots(state)
    continuation = bool(runtime.context and runtime.context.final_continuation)
    turn_id = state.get("turn_id")
    if not continuation and intent_configured() and turn_id not in (state.get("intents") or {}):
        # Read once per customer turn, before anything that depends on what they meant.
        # A failed read is recorded too (None), so the next pass of this turn does not retry.
        # The runtime starts the read with the turn; awaited here, not started here.
        task = getattr(runtime.context, "intent_task", None) if runtime.context else None
        if task is not None:
            try:
                reading = await task
            except Exception:  # noqa: BLE001 - an unread turn takes the safe side
                reading = None
        else:
            reading = await read_intent(previous_agent_reply(state),
                                        current_customer_message(state))
        patch["intents"] = {**(state.get("intents") or {}), turn_id: reading}
    patch["turn"] = classify_turn({**state, **patch}, continuation=continuation)
    return patch


async def quote_node(state: AgentState) -> dict:
    """Snapshot the quote, and keep what the tools just taught us about SKUs.

    Learned here rather than in ``working_node`` because of where each one sits: the
    working node runs once at the start of a turn, before any tool, so it never sees
    this turn's catalog or pricing results, and ``tool_calls`` is empty until the
    observe node settles them. This node runs straight after the tool and reads the
    same outcomes the quote comes from, so it is the first point where a resolved SKU
    exists at all.

    Keeping it matters because the evidence does not survive the turn. A customer who
    is quoted a product in one turn and says "len don cho chi di" in the next leaves
    nothing to resolve against -- and an unresolved product cannot become a cart line,
    so the order guard refuses an order for a product commerce had already confirmed.
    """
    patch = dict(capture_quote(state))
    items = catalog_items(state)
    index = {**(state.get("resolved_skus") or {}), **resolution_index(items)}
    if index != (state.get("resolved_skus") or {}):
        patch["resolved_skus"] = index
    rows = product_rows(items)
    if rows != (state.get("known_products") or []):
        patch["known_products"] = rows
    # The cart is settled here as well, for the same reason the index is: it was built
    # before any tool ran, so a line whose SKU only became resolvable from this turn's
    # results is missing from it. Leaving that lag in place put the quote's cart and the
    # session's cart out of step within a single turn, which reads as "cart_changed"
    # when nothing changed.
    #
    # Only an empty cart is filled. A basket the customer actually built is theirs, and
    # a tool result is not permission to rewrite it.
    if not (state.get("cart") or []):
        settled = cart_from_slots(state.get("working_slots") or {}, items, index)
        if settled:
            patch["cart"] = settled
    return patch
