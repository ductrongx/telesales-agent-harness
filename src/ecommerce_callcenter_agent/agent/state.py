"""LangGraph working state, matching docs/architecture.md §2.1.

TypedDict describes graph channels; it does not validate input or create defaults.
The harness initializes a session and nodes return partial updates. Validate payloads
with contracts.py before storing their model_dump(mode="json") dictionaries here.
"""
from __future__ import annotations

from typing import Annotated

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import JsonValue
from typing_extensions import NotRequired, TypedDict

from .contracts import BusinessDate, Channel, IdentityStatus, Stage, ToolCall


class MemoryContext(TypedDict):
    query: str
    items: list[dict[str, JsonValue]]


class ConfirmedSlot(TypedDict):
    value: JsonValue
    source_turn_id: str


class PendingItem(TypedDict):
    id: str
    kind: str
    subject_ref: str
    question: str
    proposed_value: JsonValue
    source_turn_id: str


class CartLine(TypedDict):
    line_id: str
    sku: str
    qty: int


class QuoteSnapshot(TypedDict):
    cart_snapshot: list[CartLine]
    quotes: list[dict[str, JsonValue]]
    quoted_on: BusinessDate
    source_tool_call_ids: list[str]


class TurnResult(TypedDict):
    fingerprint: str
    response: dict[str, JsonValue]


class AgentState(TypedDict):
    session_id: str
    turn_id: str
    customer_ref: str | None
    identity_status: IdentityStatus
    channel: Channel
    call_date: BusinessDate
    owner: str
    version: int
    stage: Stage
    messages: Annotated[list[BaseMessage], add_messages]
    conversation_summary: str
    # Absent until Perceive succeeds; do not invent a greeting/other result at bootstrap.
    # Dictionary representation of validated PerceptionResult, not a second schema.
    perception: NotRequired[dict[str, JsonValue]]
    memory_context: MemoryContext
    confirmed_slots: dict[str, ConfirmedSlot]
    pending_items: list[PendingItem]
    cart: list[CartLine]
    quote_snapshot: QuoteSnapshot | None
    handoff_requested: bool
    tool_calls: list[ToolCall]
    # Finalized turns, including failures; runtime metadata, never model context.
    turn_results: NotRequired[dict[str, TurnResult]]
