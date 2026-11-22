"""Context budget: what the model is shown of a long conversation, and in what order."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

CONVERSATION_BUDGET_TOKENS = 4000
#: The tail a trim may never reach: a call with no recent turns is unanswerable.
MIN_RECENT_BLOCKS = 4
_DATED_TOOLS = frozenset({"pricing_get_quote", "pricing_quote_order", "inventory_check"})


def count_tokens(messages: Sequence[dict], model: str = "gpt-4o-mini") -> int:
    """Token count for an assembled request, or a character estimate if that fails."""
    try:
        from litellm import token_counter

        return int(token_counter(model=model, messages=list(messages)))
    except Exception:  # noqa: BLE001 - a measurement must not be able to fail a turn
        text = "".join(str(message.get("content") or "") for message in messages)
        return len(text) // 2


@dataclass(frozen=True)
class Block:
    """One indivisible run of messages."""

    messages: tuple[BaseMessage, ...]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(m.id for m in self.messages if m.id)

    @property
    def complete(self) -> bool:
        """Does every tool call in this block have an answer?"""
        head = self.messages[0]
        if not isinstance(head, AIMessage):
            return True
        expected = {call["id"] for call in head.tool_calls}
        expected |= {call["id"] for call in head.invalid_tool_calls}
        answered = {m.tool_call_id for m in self.messages[1:]
                    if isinstance(m, ToolMessage)}
        return expected <= answered


def blocks(messages: Iterable[BaseMessage]) -> list[Block]:
    """Group a history so that no trim can split a tool call from its results."""
    grouped: list[list[BaseMessage]] = []
    for message in messages:
        if isinstance(message, ToolMessage) and grouped \
                and isinstance(grouped[-1][0], AIMessage) \
                and (grouped[-1][0].tool_calls or grouped[-1][0].invalid_tool_calls):
            grouped[-1].append(message)
            continue
        grouped.append([message])
    return [Block(tuple(group)) for group in grouped]


@dataclass
class ContextPlan:
    """The conversation part of one request, and what it cost."""

    messages: list[BaseMessage] = field(default_factory=list)
    #: Removed to fit the budget. Nothing stands in for these: the prompt is told the
    #: count so it can treat the history as incomplete rather than as the whole call.
    trimmed: list[str] = field(default_factory=list)
    tokens: int = 0
    over_budget: bool = False


def build_context(messages: Sequence[BaseMessage], state: dict, *,
                  budget: int = CONVERSATION_BUDGET_TOKENS,
                  keep_recent: int = MIN_RECENT_BLOCKS) -> ContextPlan:
    """Assemble the history the model sees, trimmed to fit, with stale prices withheld.

    Nothing folds the history any more, so the budget is met by dropping whole blocks
    rather than by replacing them with a summary. What goes is counted and reported; the
    prompt is never left to read a gap as the whole conversation.
    """
    grouped_body = blocks(withhold_stale_prices(list(messages), state))
    keep_from = _first_protected(grouped_body, state, keep_recent)
    fitted, trimmed = _fit_to_budget(grouped_body, budget, keep_from)

    plan = ContextPlan(
        messages=[message for block in fitted for message in block.messages],
        trimmed=trimmed)
    plan.tokens = count_tokens(_as_request(blocks(plan.messages)))
    plan.over_budget = plan.tokens > budget
    return plan


def _first_protected(grouped: Sequence[Block], state: dict, keep_recent: int) -> int:
    """The index from which no block may be trimmed.

    Two things are never dropped: the recent tail, because a conversation with no recent
    turns cannot be answered, and anything from the turn being answered right now.
    """
    protected = max(0, len(grouped) - max(keep_recent, 1))
    turn_id = state.get("turn_id")
    for index, block in enumerate(grouped):
        if any(message.additional_kwargs.get("turn_id") == turn_id
               for message in block.messages):
            return min(protected, index)
    return protected


DROP_CHUNK_BLOCKS = 4


def _fit_to_budget(grouped: Sequence[Block], budget: int,
                   keep_from: int) -> tuple[list[Block], list[str]]:
    """Drop whole blocks, oldest first, until the request fits or nothing may go.

    Oldest first because recency is the cheapest available proxy for relevance here, and
    whole blocks because a tool call separated from its result is worse than absent.
    Returning early when it already fits keeps the common short conversation free.
    """
    kept = list(grouped)
    trimmed: list[str] = []

    def measure(candidate: Sequence[Block]) -> int:
        return count_tokens(_as_request(candidate))

    while keep_from > 0 and measure(kept) > budget:
        # Drop a chunk, not one block: the start of the history then stays put for about
        # DROP_CHUNK_BLOCKS turns and the provider's prompt cache keeps hitting on it.
        count = min(DROP_CHUNK_BLOCKS, keep_from)
        for block in kept[:count]:
            trimmed.extend(block.ids)
        kept = kept[count:]
        keep_from -= count
    return kept, trimmed


def withhold_stale_prices(messages: Sequence[BaseMessage], state: dict) -> list[BaseMessage]:
    """Replace a superseded price in the history with the record that it was looked up."""
    from ecommerce_callcenter_agent.agent.working import quote_status

    status, reason = quote_status(state)
    live = set()
    if status == "valid":
        live = set((state.get("quote_snapshot") or {}).get("source_tool_call_ids") or [])
    turn_id = state.get("turn_id")
    # The latest result per lookup subject (tool and product). An older result that says
    # exactly what the latest one says is not stale: a re-quote at the same price, a stock
    # check with the same count. Withholding it would rewrite the history the provider has
    # cached, every turn, for a figure that never changed.
    # Only a *later* lookup can vouch for an older one; a result never vouches for itself,
    # so a price whose cart changed or whose stock was never re-checked is still withheld.
    latest: dict[tuple, tuple[str, Any]] = {}
    for message in messages:
        if isinstance(message, ToolMessage) and message.name in _DATED_TOOLS:
            subject = _lookup_subject(message)
            if subject is not None:
                latest[subject] = (message.tool_call_id, _result_data(message))
    result: list[BaseMessage] = []
    for message in messages:
        if not isinstance(message, ToolMessage) or message.name not in _DATED_TOOLS:
            result.append(message)
            continue
        if message.tool_call_id in live:
            result.append(message)
            continue
        if message.additional_kwargs.get("turn_id") == turn_id:
            result.append(message)
            continue
        if not _carries_a_live_figure(message):
            result.append(message)
            continue
        subject = _lookup_subject(message)
        newer = latest.get(subject) if subject is not None else None
        if newer is not None and newer[0] != message.tool_call_id \
                and reason != "quoted_on_another_business_date" \
                and newer[1] == _result_data(message):
            result.append(message)
            continue
        result.append(message.model_copy(update={"content": json.dumps({
            "historical": True,
            "tool": message.name,
            "reason": reason or "superseded_by_a_later_lookup",
            "price_withheld": True,
            "note": ("Báo giá của ngày khác, không phải giá hôm nay. Gọi lại công cụ nếu cần giá."
                     if reason == "quoted_on_another_business_date"
                     else "Đã có kết quả mới hơn ở sau trong cuộc gọi; dùng kết quả đó."),
        }, ensure_ascii=False)}))
    return result


def _result_data(message: ToolMessage) -> Any:
    """The figures a lookup returned (its ``data``), or None when it returned none."""
    try:
        payload = json.loads(message.content if isinstance(message.content, str) else "null")
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    return payload.get("data", payload)


def _lookup_subject(message: ToolMessage) -> tuple | None:
    """What a dated lookup was about: the tool and the product(s) it priced or counted."""
    data = _result_data(message)
    if not isinstance(data, dict):
        return None
    if message.name == "pricing_quote_order":
        skus = tuple(sorted(str(unit.get("sku")) for unit in data.get("units") or []
                            if isinstance(unit, dict) and unit.get("sku")))
        return (message.name, skus) if skus else None
    sku = data.get("sku")
    return (message.name, str(sku)) if sku else None


def _carries_a_live_figure(message: ToolMessage) -> bool:
    """Did this result come back with a number someone could quote?"""
    try:
        payload = json.loads(message.content if isinstance(message.content, str) else "null")
    except (TypeError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("error"):
        return False
    data = payload.get("data", payload)
    return isinstance(data, dict) and not data.get("error") and any(
        isinstance(value, int) and not isinstance(value, bool) for value in data.values())


def _as_request(grouped: Sequence[Block]) -> list[dict[str, Any]]:
    """A token-countable shape for a set of blocks, without a full provider conversion."""
    request = []
    for block in grouped:
        for message in block.messages:
            content = message.content
            request.append({
                "role": {"human": "user", "ai": "assistant", "tool": "tool"}.get(
                    getattr(message, "type", "system"), "system"),
                "content": content if isinstance(content, str) else json.dumps(
                    content, ensure_ascii=False),
            })
    return request
