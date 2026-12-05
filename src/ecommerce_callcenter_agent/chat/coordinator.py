"""Host-owned session coordination; consumes explicit state, never evaluation traces."""
from __future__ import annotations

import asyncio
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError, model_validator

from .errors import ChatError
from .store import ChatStore


class _HandoffNotice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    turn_id: str
    status: Literal["queued", "unknown", "failed"]
    brief: dict[str, JsonValue] | None
    ticket_id: str | None

    @model_validator(mode="after")
    def confirmed_transfer(self):
        if not self.turn_id.strip():
            raise ValueError("A handoff requires its originating turn")
        if self.status in ("queued", "unknown") and not self.brief:
            raise ValueError("A waiting handoff requires a brief")
        if self.status == "queued" and not (self.ticket_id or "").strip():
            raise ValueError("Queued requires a confirmed provider ticket")
        return self


class _CallbackNotice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    turn_id: str
    callback_at: str
    moved_from: str | None = None
    move_reason: str | None = None
    external_callback_id: str | None = None
    replaces_external_id: str | None = None
    #: Khách nói rõ muốn thêm một cuộc hẹn nữa. Mặc định là không: một hội thoại có một
    #: lịch đang mở, nên một giờ mới là một lần dời chứ không phải một việc thứ hai.
    additional: bool = False
    note: str = ""
    action: Literal["create", "reschedule", "add", "cancel"] | None = None
    target_id: str | None = None
    expected_at: str | None = None
    customer_ref: str | None = None
    phone_token: str | None = None

    @model_validator(mode="after")
    def bookable(self):
        if not self.turn_id.strip():
            raise ValueError("A callback requires its originating turn")
        # Giờ hẹn phải là giờ địa phương dạng YYYY-MM-DDTHH:MM, đúng như cột trong SQLite.
        from ecommerce_callcenter_agent.callback_rules import parse, stamp

        if stamp(parse(self.callback_at)) != self.callback_at:
            raise ValueError("callback_at must be a local YYYY-MM-DDTHH:MM moment")
        if self.action in ("reschedule", "cancel") and not (
                self.target_id and self.expected_at and self.customer_ref):
            raise ValueError("A callback change requires a scoped target")
        return self


class ConversationCoordinator:
    """Serializes short coordination changes, never holds this lock during inference.

    Runtime RAM represents the live session. SQLite retains messages, handoff and
    assignment; only those coordination fields are reconciled, not working slots,
    history, tool state or the PII vault. An empty runtime checkpoint stays empty.
    """

    def __init__(self, store: ChatStore, runtime):
        self.store = store
        self.runtime = runtime
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, conversation_id: str) -> asyncio.Lock:
        return self._locks.setdefault(conversation_id, asyncio.Lock())

    def _consume_notice(self, conversation_id: str, state: dict) -> None:
        status = state.get("handoff_status", "none")
        if status in ("none", "accepted", "closed"):
            return
        if status not in ("queued", "unknown", "failed"):
            raise ChatError("invalid_handoff_state")
        turn_id = state.get("handoff_turn_id")
        if turn_id is not None and turn_id != state.get("turn_id"):
            # A previous turn's failed notice must not become a new turn's handoff.
            return
        try:
            notice = _HandoffNotice.model_validate({
                "turn_id": turn_id, "status": status,
                "brief": state.get("handoff_brief"),
                "ticket_id": state.get("handoff_ticket_id"),
            })
        except ValidationError:
            raise ChatError("invalid_handoff_state") from None
        provider = "workspace" if (notice.ticket_id or "").startswith("LOCAL-") else "agent-state"
        handoff = self.store.start_handoff(
            conversation_id, turn_id=notice.turn_id, call_id="state",
            brief=notice.brief, provider=provider)
        # A published notice is immutable for one originating turn. Do not silently
        # attach a changed brief or another provider ticket to an existing case.
        if handoff["brief_snapshot"] != notice.brief:
            raise ChatError("handoff_conflict")
        if handoff["provider_status"] != "submitting" and (
                handoff["provider_status"] != notice.status
                or handoff["external_ticket_id"] != notice.ticket_id):
            raise ChatError("handoff_conflict")
        self.store.settle_handoff(
            handoff["id"], status=notice.status, external_ticket_id=notice.ticket_id,
            error_code={"failed": "handoff_rejected", "unknown": "handoff_outcome_unknown"}.get(notice.status))

    def _consume_address_requests(self, conversation_id: str, state: dict) -> None:
        """This turn's address changes wait for a staff confirmation (the tool only files them)."""
        from ecommerce_callcenter_agent.agent.checkout import tool_events

        record = getattr(self.store, "record_address_request", None)
        if record is None:
            return
        for event in tool_events(state):
            data, args = event.get("data") or {}, event.get("args") or {}
            if (event.get("name") != "order_update" or not event.get("ok")
                    or event.get("turn_id") != state.get("turn_id")
                    or (data.get("action") or args.get("action")) != "update_address"):
                continue
            order_id = data.get("order_id") or args.get("order_id")
            address = data.get("address") or args.get("reason")
            if order_id and isinstance(address, str) and address.strip():
                record(conversation_id, turn_id=event["turn_id"], order_id=str(order_id),
                       address=address.strip(), provider_request_id=data.get("request_id"))

    def _consume_callbacks(self, conversation_id: str, state: dict) -> list[dict]:
        """Apply notices from this turn. SQLite owns the appointment and its events."""
        notices = state.get("callback_notices") or []
        if not isinstance(notices, list):
            raise ChatError("invalid_callback_state")
        committed = []
        with self.store.transaction():
            for raw in notices:
                try:
                    notice = _CallbackNotice.model_validate(raw)
                except (ValidationError, ValueError):
                    raise ChatError("invalid_callback_state") from None
                if notice.turn_id != state.get("turn_id"):
                    continue
                if notice.customer_ref and notice.customer_ref != (
                        state.get("identity") or {}).get("customer_ref"):
                    continue
                if notice.action == "cancel":
                    self.store.cancel_customer_callback(
                        conversation_id, customer_ref=notice.customer_ref,
                        target_id=notice.target_id, expected_at=notice.expected_at)
                    committed.append(raw)
                    continue
                self.store.record_callback(
                    conversation_id, turn_id=notice.turn_id, callback_at=notice.callback_at,
                    moved_from=notice.moved_from, move_reason=notice.move_reason,
                    note=notice.note, external_callback_id=notice.external_callback_id,
                    source="agent", replaces_external_id=notice.replaces_external_id,
                    additional=notice.additional, target_id=notice.target_id,
                    expected_at=notice.expected_at, customer_ref=notice.customer_ref,
                    phone_token=notice.phone_token)
                committed.append(raw)
        return committed

    async def _write_ram(self, conversation: dict, state: dict, *, force_owner=False) -> None:
        owner = "closed" if conversation["status"] == "closed" else conversation["owner_type"]
        if (state and state.get("owner") != owner) or (not state and force_owner):
            # This existing API also invalidates in-flight branches outside the checkpoint.
            await self.runtime.set_owner(conversation["id"], owner)
            state = await self.runtime.session_state(conversation["id"])
        if not state:
            return
        handoff = self.store.latest_handoff(conversation["id"])
        desired = {
            "handoff_brief": handoff["brief_snapshot"] if handoff else None,
            "handoff_status": handoff["status"] if handoff else "none",
            "handoff_ticket_id": handoff["external_ticket_id"] if handoff else None,
            "handoff_turn_id": handoff["turn_id"] if handoff else None,
            "assigned_staff_id": conversation["assigned_staff_id"],
        }
        patch = {
            key: value for key, value in desired.items()
            if state.get(key, "none" if key == "handoff_status" else None) != value
        }
        if patch:
            await self.runtime.graph.aupdate_state(
                {"configurable": {"thread_id": conversation["id"]}},
                patch, as_node="orchestrator")

    async def refresh(self, conversation_id: str, *, consume_callbacks=True) -> dict:
        async with self._lock(conversation_id):
            conversation = self.store.get_conversation(conversation_id)
            state = await self.runtime.session_state(conversation_id)
            settled = bool(
                state and (
                    state.get("final_response") is not None
                    or (state.get("orchestration") or {}).get("stop_reason") in ("error", "staff_owned")
                )
            )
            if settled:
                identity = state.get("identity") or {}
                customer_name = None
                if identity.get("status") == "resolved":
                    matches = identity.get("matches") or []
                    match = next((m for m in matches if m.get("customer_ref") == identity.get("customer_ref")), None)
                    customer_name = ((match or {}).get("customer_data") or {}).get("name")
                conversation = self.store.set_identity(
                    conversation_id, identity_status=identity.get("status", "unresolved"),
                    customer_ref=identity.get("customer_ref"), customer_name=customer_name)
                self._consume_notice(conversation_id, state)
                pending = state.get("callback_notices") or []
                committed = (self._consume_callbacks(conversation_id, state)
                             if consume_callbacks and state.get("final_response") else [])
                if consume_callbacks and state.get("final_response"):
                    self._consume_address_requests(conversation_id, state)
                if committed:
                    # Clear only after SQLite commits; replay after a checkpoint failure
                    # is safe because the store deduplicates committed notices.
                    patch = {"callback_notices": [n for n in pending if n not in committed]}
                    plan = state.get("callback_plan") or {}
                    if any(n["turn_id"] == plan.get("attempt_turn") for n in committed):
                        patch["callback_plan"] = {**plan, "status": "stored"}
                    await self.runtime.graph.aupdate_state(
                        {"configurable": {"thread_id": conversation_id}},
                        patch, as_node="orchestrator")
                conversation = self.store.get_conversation(conversation_id)
                await self._write_ram(conversation, state)
            return conversation

    async def commit_copilot_actions(self, conversation_id: str, *, paused: bool) -> None:
        async with self._lock(conversation_id):
            state = await self.runtime.session_state(conversation_id)
            self._consume_notice(conversation_id, state)
            committed = self._consume_callbacks(conversation_id, state)
            if committed and not paused:
                await self.runtime.graph.aupdate_state(
                    {"configurable": {"thread_id": conversation_id}},
                    {"callback_notices": [n for n in state.get("callback_notices", [])
                                          if n not in committed]}, as_node="orchestrator")

    async def accept(self, handoff_id: str, *, staff_id: str) -> dict:
        handoff = self.store.get_handoff(handoff_id)
        conversation_id = handoff["conversation_id"]
        async with self._lock(conversation_id):
            handoff = self.store.accept_handoff(handoff_id, staff_id=staff_id)
            state = await self.runtime.session_state(conversation_id)
            await self._write_ram(self.store.get_conversation(conversation_id), state, force_owner=True)
            return handoff

    async def close(self, conversation_id: str) -> dict:
        async with self._lock(conversation_id):
            previous = self.store.get_conversation(conversation_id)
            closed = self.store.close_conversation(conversation_id)
            state = await self.runtime.session_state(conversation_id)
            await self._write_ram(closed, state, force_owner=True)
            if previous["status"] != "closed" and state:
                self.runtime.close_session(state)
            return closed
