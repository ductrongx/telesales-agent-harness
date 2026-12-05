"""Working nodes — what this turn said, and what commerce actually answered."""
import re

from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime

from ecommerce_callcenter_agent.agent.context import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.agent.turn_kind import (
    classify_turn, current_customer_message, previous_agent_reply,
)
from ecommerce_callcenter_agent.perception.intent import read as read_intent
from ecommerce_callcenter_agent.agent.working import (
    capture_quote, cart_from_slots, catalog_items, observe_slots, product_rows,
    resolution_index,
)


async def working_node(state: AgentState, runtime: Runtime[LLMContext]) -> dict:
    patch = observe_slots(state)
    continuation = bool(runtime.context and runtime.context.final_continuation)
    turn_id = state.get("turn_id")
    text = current_customer_message(state)
    if not continuation and text.strip() and turn_id not in (state.get("intents") or {}):
        # Read once per customer turn, before anything that depends on what they meant.
        typed = next((m.content for m in reversed(state.get("messages") or [])
                      if isinstance(m, HumanMessage) and m.additional_kwargs.get("turn_id") == turn_id
                      and isinstance(m.content, str)), None)
        speaker_name = None
        if runtime.context and runtime.context.trust:
            from ecommerce_callcenter_agent.agent.nodes.tool import _identity_record

            record = _identity_record(state, runtime.context) or {}
            name = record.get("name") or (record.get("customer") or {}).get("name")
            if isinstance(name, str):
                speaker_name = name
        patch["intents"] = {**(state.get("intents") or {}),
                            turn_id: read_intent(previous_agent_reply(state), text, typed=typed,
                                                 speaker_name=speaker_name)}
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
    current_cart = state.get("cart") or []
    settled = cart_from_slots(state.get("working_slots") or {}, items, index)
    if not current_cart:
        if settled:
            patch["cart"] = settled
    elif len(current_cart) == 1 and len(settled) == 1:
        # When the customer explicitly switched to a different product in this turn and its
        # SKU only became resolvable after this turn's catalog/pricing tools ran, replace
        # the stale single-item cart (unless the turn asked to add an item).
        from ecommerce_callcenter_agent.agent.working import PRODUCT_SLOT, normalise

        product_slot = (state.get("working_slots") or {}).get(PRODUCT_SLOT) or {}
        if (product_slot.get("status") == "confirmed"
                and product_slot.get("source_turn_id") == state.get("turn_id")
                and settled[0].get("sku") != current_cart[0].get("sku")
                and not re.search(r"\b(?:them|mua them|lay them|bo sung|va ca)\b",
                                  normalise(current_customer_message(state)))):
            patch["cart"] = settled
    return patch
