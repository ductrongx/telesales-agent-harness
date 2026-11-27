"""Shared graph state; nodes replace groups with validated partial updates."""
from __future__ import annotations

from typing import Annotated, Literal

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import JsonValue
from typing_extensions import NotRequired, TypedDict

from .contracts import BusinessDate, Channel, IdentityStatus, Stage, ToolCall


class IdentityIdentifiers(TypedDict, total=False):
    phone_ref: str
    fb_id_ref: str
    zalo_id_ref: str


class IdentityMatch(TypedDict):
    customer_ref: str
    identifiers: IdentityIdentifiers
    customer_data: dict[str, JsonValue]


class IdentityState(TypedDict):
    status: IdentityStatus
    customer_ref: str | None
    identifiers: IdentityIdentifiers
    matches: list[IdentityMatch]
    reason: str
    input_revision: int
    checked_revision: int | None


class PolicyContext(TypedDict):
    items: list[dict[str, JsonValue]]
    sources: list[JsonValue]
    refreshed_for_turn_id: str | None


class EpisodicScope(TypedDict):
    session_id: str
    customer_ref: str


class EpisodicContext(TypedDict):
    items: list[dict[str, JsonValue]]
    sources: list[JsonValue]
    snapshot_scope: EpisodicScope | None


class ProfileContext(TypedDict):
    data: dict[str, JsonValue]
    customer_ref: str | None
    version: int | None
    # Slots the agent must not ask openly about, and ones that need re-confirming. They live
    # here rather than beside the facts because they are derived labels, not values: a caller
    # reading `data` for a value must not find a warning string among the facts.
    must_not_ask: list[str]
    stale_warnings: list[str]
    open_questions: list[str]


class CommerceContext(TypedDict):
    """What commerce told this customer before, as history rather than as current state.

    Separate from ``profile`` on purpose: a price is true of a moment, not of a person. Each
    entry carries the business date it was quoted on so the agent can say "hôm 22/10 bên em
    báo chị X" and still ask the tool what today's price is.
    """
    quotes_history: list[dict[str, JsonValue]]
    orders: list[dict[str, JsonValue]]
    #: Open needs spanning calls, each with whether it has gone quiet.
    journeys: list[dict[str, JsonValue]]


class RetrievalContext(TypedDict):
    policy: PolicyContext
    episodic: EpisodicContext
    profile: ProfileContext
    commerce: CommerceContext
    status: RetrievalStatus


class RetrievalStatus(TypedDict):
    policy_turn_id: str | None
    episodic_scope: EpisodicScope | None
    profile_turn_id: str | None
    errors: list[str]
    policy_status: NotRequired[str]
    episodic_status: NotRequired[str]
    profile_status: NotRequired[str]
    episodic_source: NotRequired[str]
    profile_source: NotRequired[str]


class OrchestrationState(TypedDict):
    next_action: Literal["identity", "retrieval", "tools", "agent", "respond"] | None
    task: dict[str, JsonValue] | None
    last_result: dict[str, JsonValue] | None
    step_count: int
    tool_outcomes: list[dict[str, JsonValue]]
    #: Loop-clock time of the first orchestrator pass of this turn; None until then.
    budget_started_at: float | None
    #: True once the host has issued this turn's prefetch calls, so it does so only once.
    prefetched: bool
    tool_rounds: int
    tool_repairs: int
    stop_reason: str
    identity_attempted_for_turn_id: str | None


class ProfileUpdate(TypedDict):
    patch: dict[str, JsonValue]
    source_turn_id: str
    status: Literal["pending", "failed"]




class WorkingSlot(TypedDict):
    """One value this session has heard, and how sure we are of it.

    ``status`` moves stated -> pending -> confirmed, and ``evidence`` holds the verbatim
    fragments that moved it. Only ``confirmed`` is permission to act, and it is mirrored into
    ``confirmed_slots`` so that group keeps meaning exactly what its name says.
    """
    name: str
    scope: str
    value: JsonValue
    status: Literal["stated", "pending", "confirmed"]
    evidence: list[str]
    source_turn_id: str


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
    """Evidence of what pricing answered for one cart on one business date.

    Never a standing price. ``cart_snapshot`` is the cart as it stood when the lookup ran, so
    whether the quote is still current is computed by comparison rather than stored and kept
    in step by hand. ``quoted_on`` is the business date the lookup used, not the day it ran.
    """
    cart_snapshot: list[CartLine]
    quotes: list[dict[str, JsonValue]]
    quoted_on: str
    source_tool: NotRequired[str]
    product_names: NotRequired[list[str]]
    #: Runtime call ids from the tool messages, for reconciling a turn against its lookups.
    #: Deliberately absent from both the prompt and the BTC trace.
    source_tool_call_ids: list[str]
    #: Bumped only when the stored evidence actually differs, so a replayed turn that
    #: re-quotes the same price at the same date leaves one revision rather than two.
    revision: int


class TurnResult(TypedDict):
    fingerprint: str
    response: dict[str, JsonValue]


class AgentState(TypedDict):
    session_id: str
    turn_id: str
    channel: Channel
    call_date: BusinessDate
    owner: str
    version: int
    stage: Stage
    #: What the stage reducer carries between turns (agent/stage.py). Absent until it runs.
    stage_flags: NotRequired[list[str]]
    resume_stage: NotRequired[Stage | None]
    stage_history: NotRequired[list[dict]]
    messages: Annotated[list[BaseMessage], add_messages]
    final_response: str | None
    # Absent until Perceive succeeds; do not invent an extraction at bootstrap.
    perception: NotRequired[dict[str, JsonValue]]
    identity: IdentityState
    retrieval_context: RetrievalContext
    # Written by the brief node after retrieval; absent until then, which is a different
    # thing from a brief that found nothing. See agent.brief.
    call_brief: NotRequired[dict[str, JsonValue]]
    orchestration: OrchestrationState
    # Keyed "<scope>/<name>", e.g. "product:<sku>/color" or "session:self/room_area_m2".
    working_slots: dict[str, WorkingSlot]
    confirmed_slots: dict[str, ConfirmedSlot]
    pending_items: list[PendingItem]
    profile_update: ProfileUpdate | None
    # Typed customer evidence observed before identity resolution. Session-only; never
    # projected into model context, and discarded at every identity boundary.
    deferred_candidates: list[dict[str, JsonValue]]
    cart: list[CartLine]
    quote_snapshot: QuoteSnapshot | None
    # The deterministic kind of this turn and its signals (agent.turn_kind). Recomputed at
    # the start of every turn; it selects the output contract, never routes by itself.
    turn: NotRequired[dict[str, JsonValue]]
    #: What the customer meant, per turn of this call (perception.intent): turn_id -> reading.
    #: Kept for the call because a reason given at one turn still stands at a later one.
    intents: NotRequired[dict[str, dict[str, JsonValue]]]
    # Claims ("kind:value") the verifier accepted earlier in this call. A later turn may
    # repeat a figure the agent already stated from a source that is no longer loaded.
    verified_claims: NotRequired[list[str]]
    #: Spoken product forms this session has resolved to a canonical catalog SKU, kept
    #: across turns because the evidence is not. ``tool_calls`` holds only the current
    #: turn, so a customer who names a product in one turn and commits in a later one
    #: would otherwise have nothing left to resolve against -- and an unresolved product
    #: cannot become a cart line, which is how an order ends up refused for a product
    #: the catalog had already confirmed. Public catalog facts, not customer data, but
    #: the keys are things the customer said, so it is cleared with the rest of the
    #: private context when the caller changes.
    resolved_skus: dict[str, str]
    #: The product the conversation is on, as the model read the agent's last reply and the
    #: customer's words (agent.advice): {"sku", "recommended", "customer_chose", "turn_id"}.
    #: Explicit state, not inferred from which price was said last. Absent until a reply
    #: names a product.
    product_focus: NotRequired[dict[str, JsonValue] | None]
    #: Catalog rows this session has seen, reduced to what resolution needs: the sku,
    #: the name, and each variant with its size and colour. Kept for the same reason as
    #: ``resolved_skus`` -- the tool results they come from do not survive the turn --
    #: and kept *as well*, because a name-to-sku map cannot say whether a sku is a
    #: parent with variants or a thing that can be ordered. Without that distinction a
    #: parent silently stood in for a variant nobody chose.
    known_products: list[dict]
    tool_calls: list[ToolCall]
    # Tool attempts a guard refused, which never reach ``tool_calls`` because they have no
    # trace. Runtime diagnostics, not customer memory: never projected into a prompt, and
    # deliberately kept out of the BTC trace, whose grader matches order.create on
    # arguments alone and would read a refused attempt as a created order.
    rejected_calls: NotRequired[list[dict[str, JsonValue]]]
    # Runtime coordination metadata, never included in model context.
    turn_results: dict[str, TurnResult]
    # Optional host coordination metadata. The tool node writes brief/status/ticket/turn
    # after a handoff_transfer that queued (or may have queued) a ticket; the host owns
    # accepted/closed and assignment. These fields are not part of model context.
    handoff_brief: NotRequired[dict[str, JsonValue] | None]
    handoff_status: NotRequired[Literal["none", "queued", "unknown", "failed", "accepted", "closed"]]
    handoff_ticket_id: NotRequired[str | None]
    handoff_turn_id: NotRequired[str | None]
    # Lịch hẹn gọi lại đã chốt trong lượt này, theo đúng cùng cách: tool node ghi vào đây
    # sau một schedule_callback thành công, host đọc rồi lưu vào sổ lịch của nó. Không
    # thuộc model context. Chỉ của lượt hiện tại — host tiêu thụ xong thì lượt sau ghi lại.
    callback_notices: NotRequired[list[dict[str, JsonValue]] | None]
    callback_observed: NotRequired[bool]
    callback_plan: NotRequired[dict[str, JsonValue] | None]
    assigned_staff_id: NotRequired[str | None]


def initial_identity(input_revision: int = 0) -> IdentityState:
    return {
        "status": "unresolved", "customer_ref": None, "identifiers": {},
        "matches": [], "reason": "no_identifier",
        "input_revision": input_revision, "checked_revision": None,
    }


def initial_retrieval_context() -> RetrievalContext:
    return {
        "policy": {"items": [], "sources": [], "refreshed_for_turn_id": None},
        "episodic": {"items": [], "sources": [], "snapshot_scope": None},
        "profile": {"data": {}, "customer_ref": None, "version": None,
                    "must_not_ask": [], "stale_warnings": [], "open_questions": []},
        "commerce": {"quotes_history": [], "orders": [], "journeys": []},
        "status": {"policy_turn_id": None, "episodic_scope": None,
                   "profile_turn_id": None, "errors": [],
                   "policy_status": "not_attempted",
                   "episodic_status": "not_applicable",
                   "profile_status": "not_applicable"},
    }


def initial_orchestration() -> OrchestrationState:
    return {
        "next_action": None, "task": None, "last_result": None, "step_count": 0,
        "tool_outcomes": [], "tool_rounds": 0, "tool_repairs": 0, "stop_reason": "final",
        "identity_attempted_for_turn_id": None, "budget_started_at": None,
        "prefetched": False,
    }
