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
        handoff = self.store.start_handoff(
            conversation_id, turn_id=notice.turn_id, call_id="state",
            brief=notice.brief, provider="agent-state")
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

    async def refresh(self, conversation_id: str) -> dict:
        async with self._lock(conversation_id):
            conversation = self.store.get_conversation(conversation_id)
            state = await self.runtime.session_state(conversation_id)
            if state:
                identity = state.get("identity") or {}
                conversation = self.store.set_identity(
                    conversation_id, identity_status=identity.get("status", "unresolved"),
                    customer_ref=identity.get("customer_ref"))
                self._consume_notice(conversation_id, state)
                conversation = self.store.get_conversation(conversation_id)
                await self._write_ram(conversation, state)
            return conversation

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
