"""Operational chat service used by FastAPI, never by the agent or eval runner."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, CallOpeningRequest
from ecommerce_callcenter_agent.agent.memory import recall_patch
from .coordinator import ConversationCoordinator
from .errors import ChatError
from .store import ChatStore


_PUBLIC_CONVERSATION = (
    "id", "channel", "call_date", "status", "owner_type", "assigned_staff_id",
    "version", "created_at", "updated_at", "identity_status", "customer_ref",
)


class ChatService:
    """Persist chat around the runtime; coordinate from explicit handoff state only."""

    def __init__(self, store: ChatStore, runtime, *, memory=None):
        self.store = store
        self.runtime = runtime
        self.memory = memory
        self.coordinator = ConversationCoordinator(store, runtime)
        self._locks: dict[str, asyncio.Lock] = {}
        self._started: set[str] = set()

    def manages(self, conversation_id: str) -> bool:
        try:
            self.store.get_conversation(conversation_id)
        except ChatError as error:
            if error.code == "conversation_not_found":
                return False
            raise
        return True

    def _public(self, conversation: dict) -> dict:
        result = {key: conversation[key] for key in _PUBLIC_CONVERSATION}
        handoff = self.store.latest_handoff(conversation["id"])
        result["handoff_status"] = handoff["status"] if handoff else "none"
        result["handoff_id"] = handoff["id"] if handoff else None
        return result

    async def create_conversation(self, *, channel, call_date, identifiers) -> dict:
        conversation = self.store.create_conversation(
            channel=channel, call_date=call_date, identifiers=identifiers)
        return {"conversation": self._public(conversation)}

    async def get_conversation(self, conversation_id: str) -> dict:
        return self._public(await self.coordinator.refresh(conversation_id))

    async def list_messages(self, conversation_id: str, *,
                            after_sequence: int = 0, limit: int = 50) -> list:
        return self.store.list_messages(conversation_id, after_sequence=after_sequence, limit=limit)

    async def list_conversations(self, *, owner_type=None, status=None, staff_id=None,
                                 before_id=None, limit=50) -> list:
        rows = self.store.list_conversations(
            owner_type=owner_type, status=status, staff_id=staff_id,
            before_id=before_id, limit=limit)
        return [{**{key: row[key] for key in _PUBLIC_CONVERSATION},
                 "handoff_status": row["handoff_status"], "handoff_id": row["handoff_id"],
                 "last_message": row["last_message"]} for row in rows]

    async def get_staff_context(self, conversation_id: str) -> dict:
        conversation = await self.coordinator.refresh(conversation_id)
        identity = {"status": conversation["identity_status"],
                    "customer_ref": conversation["customer_ref"]}
        memory = {"status": "disabled", "data": None}
        if self.memory is not None and self.memory.enabled:
            if identity["status"] != "resolved":
                memory = {"status": "identity_unresolved", "data": None}
            else:
                try:
                    # Reuse the existing read-only memory projection. Never generate a
                    # handoff brief here or select a customer using brief/phone hints.
                    data = recall_patch({"identity": identity, "session_id": conversation_id,
                                         "call_date": conversation["call_date"]}, self.memory)
                    memory = {"status": "available", "data": data}
                except Exception:
                    memory = {"status": "error", "data": None}
        return {"conversation": self._public(conversation),
                "handoff": self.store.latest_handoff(conversation_id),
                "identity": identity, "memory": memory}

    async def send_message(self, conversation_id: str, *,
                           client_message_id: str, content: str) -> dict:
        incoming = self.store.begin_message(
            conversation_id, client_message_id=client_message_id, content=content,
            sender_type="customer", sender_id=conversation_id)
        receipt = incoming["receipt"]
        if not incoming["is_new"]:
            conversation = self.store.get_conversation(conversation_id)
            # Retrying an old message after takeover must not deliver an AI answer as new.
            if conversation["owner_type"] == "staff" or conversation["status"] == "closed":
                return {**receipt, "agent_message": None, "error": None,
                        "status": "closed" if conversation["status"] == "closed" else "staff_owned"}
            return receipt
        if receipt["status"] != "processing":
            return receipt
        message = incoming["message"]
        try:
            async with self._locks.setdefault(conversation_id, asyncio.Lock()):
                current = await self.coordinator.refresh(conversation_id)
                if current["status"] != "active" or current["owner_type"] != "agent":
                    return self.store.finish_message(conversation_id, message["id"])
                # Chat persistence is not a runtime checkpoint/vault. Never replay history
                # or silently resume a pre-restart transaction with lost tool context.
                if conversation_id not in self._started:
                    history = self.store.list_messages(
                        conversation_id, before_sequence=message["sequence"], limit=1)
                    if history and not await self.runtime.session_state(conversation_id):
                        return self.store.finish_message(
                            conversation_id, message["id"], error_code="runtime_session_unavailable")
                    self._started.add(conversation_id)
                agent_request = AgentRequest(
                    session_id=conversation_id, turn_id=client_message_id, message=content,
                    channel=current["channel"], call_date=current["call_date"],
                    identifiers=current["identifiers"],
                    # Typed in the chat box on every channel, a simulated hotline call
                    # included: chat spelling rules apply, not the ASR number rules.
                    input_mode="text")
                response = None
                async for event in self.runtime.run_stream(agent_request):
                    if event["type"] == "sentence":
                        # Already rendered for the customer, so it is exactly what the
                        # final agent_text will contain.
                        self.store.add_event(conversation_id, "message_delta", {
                            "message_id": message["id"], "text": event["text"]})
                    elif event["type"] == "final":
                        response = event["response"]
                await self.coordinator.refresh(conversation_id)
                if response.status == "completed":
                    return self.store.finish_message(
                        conversation_id, message["id"], agent_text=response.reply)
                if response.status == "staff_owned":
                    return self.store.finish_message(conversation_id, message["id"])
                return self.store.finish_message(
                    conversation_id, message["id"],
                    error_code=response.error.code if response.error else "execution_error")
        except asyncio.CancelledError:
            self.store.finish_message(conversation_id, message["id"], error_code="turn_interrupted")
            raise
        except ChatError as error:
            return self.store.finish_message(conversation_id, message["id"], error_code=error.code)
        except Exception:
            # Preserve the incoming text and a stable receipt, never blindly repeat a tool.
            return self.store.finish_message(conversation_id, message["id"], error_code="backend_error")


    async def open_voice_call(self, conversation_id: str, *, client_message_id: str,
                              on_event: Callable[[dict], object] | None = None) -> dict:
        """The call has connected and the customer has not spoken: the agent says the first line.

        Writes a ``system`` marker row (the opening replies to it, like a customer turn), so a
        retried connect with the same ``client_message_id`` is idempotent.
        """
        incoming = self.store.begin_call_opening(conversation_id, client_message_id=client_message_id)

        def stream(current):
            return self.runtime.open_call_stream(CallOpeningRequest(
                session_id=conversation_id, turn_id=client_message_id,
                channel=current["channel"], call_date=current["call_date"],
                identifiers=current["identifiers"], output_mode="speech"))

        return await self._voice_drive(conversation_id, incoming, stream, on_event)

    async def voice_turn(self, conversation_id: str, *, client_message_id: str, content: str,
                         on_event: Callable[[dict], object] | None = None) -> dict:
        """One spoken customer turn: an STT transcript in, a reply worded to be read aloud out.

        Persisted exactly like a chat message (same receipt, lock and ownership checks); every
        runtime event is also handed to ``on_event`` as it happens, for the voice pipeline.
        """
        incoming = self.store.begin_message(
            conversation_id, client_message_id=client_message_id, content=content,
            sender_type="customer", sender_id=conversation_id)

        def stream(current):
            return self.runtime.run_stream(AgentRequest(
                session_id=conversation_id, turn_id=client_message_id, message=content,
                channel=current["channel"], call_date=current["call_date"],
                identifiers=current["identifiers"],
                input_mode="speech", output_mode="speech"))

        return await self._voice_drive(conversation_id, incoming, stream, on_event)

    async def _voice_drive(self, conversation_id, incoming, stream, on_event) -> dict:
        receipt = incoming["receipt"]
        if not incoming["is_new"]:
            conversation = self.store.get_conversation(conversation_id)
            if conversation["owner_type"] == "staff" or conversation["status"] == "closed":
                return {**receipt, "agent_message": None, "error": None,
                        "status": "closed" if conversation["status"] == "closed" else "staff_owned"}
            return receipt
        if receipt["status"] != "processing":
            return receipt
        message = incoming["message"]
        try:
            async with self._locks.setdefault(conversation_id, asyncio.Lock()):
                current = await self.coordinator.refresh(conversation_id)
                if current["status"] != "active" or current["owner_type"] != "agent":
                    return self.store.finish_message(conversation_id, message["id"])
                if conversation_id not in self._started:
                    history = self.store.list_messages(
                        conversation_id, before_sequence=message["sequence"], limit=1)
                    if history and not await self.runtime.session_state(conversation_id):
                        return self.store.finish_message(
                            conversation_id, message["id"], error_code="runtime_session_unavailable")
                    self._started.add(conversation_id)
                response = None
                async for event in stream(current):
                    if event["type"] == "sentence":
                        self.store.add_event(conversation_id, "message_delta", {
                            "message_id": message["id"], "text": event["text"]})
                    elif event["type"] == "final":
                        response = event["response"]
                    if on_event is not None:
                        result = on_event(event)
                        if inspect.isawaitable(result):
                            await result
                await self.coordinator.refresh(conversation_id)
                if response is None:
                    return self.store.finish_message(
                        conversation_id, message["id"], error_code="execution_error")
                if response.status == "completed":
                    return self.store.finish_message(
                        conversation_id, message["id"], agent_text=response.reply)
                if response.status == "staff_owned":
                    return self.store.finish_message(conversation_id, message["id"])
                return self.store.finish_message(
                    conversation_id, message["id"],
                    error_code=response.error.code if response.error else "execution_error")
        except asyncio.CancelledError:
            self.store.finish_message(conversation_id, message["id"], error_code="turn_interrupted")
            raise
        except ChatError as error:
            return self.store.finish_message(conversation_id, message["id"], error_code=error.code)
        except Exception:
            return self.store.finish_message(conversation_id, message["id"], error_code="backend_error")

    async def send_staff_message(self, conversation_id: str, *, staff_id: str,
                                 client_message_id: str, content: str) -> dict:
        return self.store.begin_message(
            conversation_id, client_message_id=client_message_id, content=content,
            sender_type="staff", sender_id=staff_id)["receipt"]

    async def list_handoffs(self, *, staff_id: str | None = None, status: str = "queued",
                            after: int = 0, limit: int = 50) -> list:
        return self.store.list_handoffs(staff_id=staff_id, status=status, after=after, limit=limit)

    async def get_handoff(self, handoff_id: str) -> dict:
        return self.store.get_handoff(handoff_id)

    async def accept_handoff(self, handoff_id: str, *, staff_id: str) -> dict:
        return await self.coordinator.accept(handoff_id, staff_id=staff_id)

    async def close_conversation(self, conversation_id: str) -> dict:
        return self._public(await self.coordinator.close(conversation_id))

    async def list_events(self, conversation_id: str, *,
                          after_id: int = 0, limit: int = 100) -> list:
        return self.store.list_events(conversation_id, after_id=after_id, limit=limit)
