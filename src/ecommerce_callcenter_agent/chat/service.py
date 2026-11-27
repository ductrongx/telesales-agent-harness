"""Operational chat service used by FastAPI, never by the agent or eval runner."""
from __future__ import annotations

import asyncio
import inspect
import re
from collections.abc import Callable

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, CallOpeningRequest
from ecommerce_callcenter_agent.agent.memory import recall_patch
from ecommerce_callcenter_agent.guardrails.output import render_chat_payload
from .coordinator import ConversationCoordinator
from .errors import ChatError
from .store import ChatStore


#: Lịch hẹn như nhân viên thấy. Không có số điện thoại thô và không có mã nhà cung cấp:
#: số đến từ chính hội thoại và vẫn đi qua PII vault như mọi bề mặt khác.
_PUBLIC_CALLBACK = (
    "id", "conversation_id", "callback_at", "moved_from", "move_reason", "note",
    "status", "attempts", "outcome", "assigned_staff_id", "source", "created_at", "updated_at",
)

_PUBLIC_CONVERSATION = (
    "id", "channel", "call_date", "status", "owner_type", "assigned_staff_id",
    "version", "created_at", "updated_at", "identity_status", "customer_ref",
)


def _standalone_callback(text: str, *, has_open_callback=False) -> bool:
    """A fresh runtime can process explicit callback instructions against SQLite."""
    from ecommerce_callcenter_agent.agent.nodes.orchestrator import (
        callback_cancel_requested, callback_move_confirmation,
    )
    from ecommerce_callcenter_agent.perception.datetimes import names_a_moment
    from ecommerce_callcenter_agent.perception.intent import _asks_for_callback

    return (callback_cancel_requested(text) or (_asks_for_callback(text) and names_a_moment(text))
            or (has_open_callback and callback_move_confirmation(text) is not None))


def _callback_in_progress(state: dict | None) -> bool:
    plan = (state or {}).get("callback_plan") or {}
    return plan.get("status") not in (None, "stored", "declined")


def _public_handoff(handoff: dict | None) -> dict | None:
    """Expose local handoff state, not the separate provider submission outcome."""
    return {key: value for key, value in handoff.items() if key != "provider_status"} if handoff else None


_PRODUCT_CODE = re.compile(r"^(?:SKU[-_])?[A-Z0-9]+(?:[-_][A-Z0-9]+)*$", re.IGNORECASE)
_INTERNAL_PRODUCT_ID = re.compile(r"^(?:[0-9a-f]{8}-[0-9a-f-]{27,}|[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+)$", re.IGNORECASE)


def _product_name(reference: object, resolver, *, has_provenance: bool = False) -> str | None:
    """Resolve a catalog SKU exactly; retain a sourced human name, never a code."""
    if not isinstance(reference, str) or not reference.strip():
        return None
    value = reference.strip()
    product = resolver.product(value) if resolver is not None else None
    if product and isinstance(product.get("name"), str) and product["name"].strip():
        return product["name"].strip()
    if has_provenance and not _PRODUCT_CODE.fullmatch(value) and not _INTERNAL_PRODUCT_ID.fullmatch(value) \
            and not value.startswith("[["):
        return value
    return None


def _resolve_context_product_names(memory_data: dict) -> dict:
    """Add catalog names to the staff projection without changing stored memory values."""
    if not isinstance(memory_data, dict):
        return memory_data
    try:
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        resolver = default_resolver()
    except (OSError, ValueError, TypeError, KeyError):
        resolver = None

    profile = memory_data.get("profile")
    facts = profile.get("data") if isinstance(profile, dict) else None
    if isinstance(facts, dict):
        for key in ("product_advised", "product_interest"):
            fact = facts.get(key)
            if not isinstance(fact, dict):
                continue
            name = _product_name(fact.get("value"), resolver,
                                 has_provenance=bool(fact.get("source")))
            if name:
                fact["product_name"] = name

    commerce = memory_data.get("commerce")
    quotes = commerce.get("quotes_history") if isinstance(commerce, dict) else None
    if isinstance(quotes, list):
        for quote in quotes:
            if not isinstance(quote, dict):
                continue
            name = (_product_name(quote.get("variant_sku"), resolver)
                    or _product_name(quote.get("sku"), resolver))
            if name:
                quote["product_name"] = name
    return memory_data


class ChatService:
    """Persist chat around the runtime; coordinate from explicit handoff state only."""

    def __init__(self, store: ChatStore, runtime, *, memory=None, callback_clock=None):
        self.store = store
        self.callback_clock = callback_clock
        self.runtime = runtime
        self.memory = memory
        self.coordinator = ConversationCoordinator(store, runtime)
        self._locks: dict[str, asyncio.Lock] = {}
        self._started: set[str] = set()

    def display_vault(self, conversation_id: str):
        """The vault a display projection of this conversation may resolve tokens with.

        The stored mapping first: it is scoped to this conversation and outlives the
        process, so history renders the same before and after a restart. The session
        vault is the fallback for a runtime that keeps its mapping only in memory.
        """
        vault = getattr(self.store, "vault", None)
        if vault is not None:
            return vault(conversation_id)
        accessor = getattr(self.runtime, "display_vault", None)
        return accessor(conversation_id) if accessor is not None else None

    def _identifiers(self, conversation_id: str, conversation: dict) -> dict:
        """The real identifiers for the agent. What is written down stays tokenised."""
        reveal = getattr(self.store, "reveal_identifiers", None)
        return reveal(conversation_id) if reveal is not None else conversation["identifiers"]

    def _bind_vault(self, conversation_id: str) -> None:
        """Let the turn mint its tokens straight into this conversation's stored vault.

        The agent, what gets written down and what a screen shows then all speak about
        the same token, and the mapping is still there after a restart.
        """
        bind = getattr(self.runtime, "bind_vault", None)
        vault = getattr(self.store, "vault", None)
        if bind is not None and vault is not None:
            bind(conversation_id, vault(conversation_id))
        callback_reader = getattr(self.runtime, "bind_callback_reader", None)
        if callback_reader is not None:
            callback_reader(conversation_id, lambda ref: self.store.open_callbacks(conversation_id, ref),
                            clock=self.callback_clock)

    def _protected(self, conversation_id: str, content: str):
        """``content`` with this conversation's tokens in place of personal data."""
        protect = getattr(self.store, "protect", None)
        if protect is None:
            return content
        safe, _ = protect(conversation_id, content)
        return safe

    async def erase_customer(self, customer_ref: str, reason: str, *, verified_by: str) -> dict:
        """Erase one customer: their conversations, their vault, and any session state.

        In-process state goes too, so a reply still in flight cannot write the data back
        after the rows are gone.
        """
        detail = self.store.erase_customer(customer_ref, reason, verified_by=verified_by)
        forget = getattr(self.runtime, "forget_session", None)
        for conversation_id in detail.get("conversations", ()):
            self._locks.pop(conversation_id, None)
            self._started.discard(conversation_id)
            if forget is not None:
                forget(conversation_id)
        # The same person's long-term memory, checkpoints and channel links, through the
        # erasure the runtime already implements. Chat rows and memory rows are two
        # stores; an erasure that cleared only one would be a half-kept promise.
        erase = getattr(self.runtime, "erase_customer", None)
        report = await erase(customer_ref, reason) if erase is not None else None
        if report is not None:
            detail = {**detail, "memory_sessions": list(getattr(report, "sessions", ())),
                      "memory_unreachable": list(getattr(report, "unreachable", ()))}
        return detail

    def conversation_of_handoff(self, handoff_id: str) -> str | None:
        """Which conversation a handoff belongs to, so its brief renders in that scope."""
        try:
            return self.store.get_handoff(handoff_id)["conversation_id"]
        except ChatError:
            return None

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

    async def list_messages(self, conversation_id: str, *, after_sequence: int = 0,
                            limit: int = 50, owner: bool = False) -> list:
        """History as a person may read it: stored tokens resolved in their own scope.

        Rendered here rather than only at the HTTP edge, so every consumer of the
        service -- the API, the voice surface, an operator script -- gets the same
        policy and none of them sees the raw token syntax.

        ``owner`` is the customer's own page: the messages they sent come back as they
        typed them. The workspace never passes it.
        """
        return render_chat_payload(
            self.store.list_messages(conversation_id, after_sequence=after_sequence,
                                     limit=limit),
            self.display_vault(conversation_id), owner=owner)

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
                    data = _resolve_context_product_names(data)
                    memory = {"status": "available", "data": data}
                except Exception:
                    memory = {"status": "error", "data": None}
        return {"conversation": self._public(conversation),
                "handoff": _public_handoff(self.store.latest_handoff(conversation_id)),
                "identity": identity, "memory": memory}

    async def send_message(self, conversation_id: str, *,
                           client_message_id: str, content: str) -> dict:
        with self.store.transaction():
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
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
                self._bind_vault(conversation_id)
                # Chat persistence is not a runtime checkpoint/vault. Never replay history
                # or silently resume a pre-restart transaction with lost tool context.
                if conversation_id not in self._started:
                    history = self.store.list_messages(
                        conversation_id, before_sequence=message["sequence"], limit=1)
                    if history and not await self.runtime.session_state(conversation_id) \
                            and not _standalone_callback(content, has_open_callback=self.store.has_open_callback(conversation_id)):
                        return self.store.finish_message(
                            conversation_id, message["id"], error_code="runtime_session_unavailable")
                    self._started.add(conversation_id)
                agent_request = AgentRequest(
                    session_id=conversation_id, turn_id=client_message_id, message=content,
                    channel=current["channel"], call_date=current["call_date"],
                    identifiers=self._identifiers(conversation_id, current),
                    # Typed in the chat box on every channel, a simulated hotline call
                    # included: chat spelling rules apply, not the ASR number rules.
                    input_mode="text")
                response = None
                from ecommerce_callcenter_agent.agent.nodes.tool import _callback_change_text
                from ecommerce_callcenter_agent.perception.intent import fold
                state = await self.runtime.session_state(conversation_id)
                from ecommerce_callcenter_agent.agent.turn_kind import previous_agent_reply
                previous = previous_agent_reply(state or {})
                hold_reply = (_callback_in_progress(state)
                              or self.store.has_open_callback(conversation_id)
                              or _callback_change_text(content)
                              or bool(re.search(r"\b(?:goi|hen|lien he)\b", fold(content)))
                              or bool(re.search(r"\b(?:goi lai|lich hen)\b", fold(previous))))
                sentences = []
                async for event in self.runtime.run_stream(agent_request):
                    if event["type"] == "sentence":
                        if hold_reply:
                            sentences.append(event["text"])
                        else:
                            self.store.add_event(conversation_id, "message_delta", {
                                "message_id": message["id"],
                                "text": self._protected(conversation_id, event["text"])})
                    elif event["type"] == "final":
                        response = event["response"]
                await self.coordinator.refresh(
                    conversation_id, consume_callbacks=response is not None and response.status == "completed")
                if response is None:
                    return self.store.finish_message(
                        conversation_id, message["id"], error_code="execution_error")
                if response.status == "completed":
                    for sentence in sentences:
                        self.store.add_event(conversation_id, "message_delta", {
                            "message_id": message["id"],
                            "text": self._protected(conversation_id, sentence)})
                    return self.store.finish_message(
                        conversation_id, message["id"],
                        agent_text=self._protected(conversation_id, response.reply))
                if response.status == "staff_owned":
                    return self.store.finish_message(conversation_id, message["id"])
                return self.store.finish_message(
                    conversation_id, message["id"],
                    error_code=response.error.code if response.error else "execution_error")
        except asyncio.CancelledError:
            self.store.finish_message(conversation_id, message["id"], error_code="turn_interrupted")
            raise
        except ChatError as error:
            if error.code == "callback_change_unidentified":
                return self.store.finish_message(
                    conversation_id, message["id"], agent_text=self._protected(
                        conversation_id, "Dạ em chưa xác định được lịch cần đổi. Chị vui lòng nhờ nhân viên kiểm tra giúp ạ."))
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
                identifiers=self._identifiers(conversation_id, current), output_mode="speech"))

        return await self._voice_drive(conversation_id, incoming, stream, on_event)

    async def voice_turn(self, conversation_id: str, *, client_message_id: str, content: str,
                         on_event: Callable[[dict], object] | None = None) -> dict:
        """One spoken customer turn: an STT transcript in, a reply worded to be read aloud out.

        Persisted exactly like a chat message (same receipt, lock and ownership checks); every
        runtime event is also handed to ``on_event`` as it happens, for the voice pipeline.
        """
        with self.store.transaction():
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
                sender_type="customer", sender_id=conversation_id)

        def stream(current):
            return self.runtime.run_stream(AgentRequest(
                session_id=conversation_id, turn_id=client_message_id, message=content,
                channel=current["channel"], call_date=current["call_date"],
                identifiers=self._identifiers(conversation_id, current),
                input_mode="speech", output_mode="speech"))

        from ecommerce_callcenter_agent.agent.nodes.tool import _callback_change_text
        from ecommerce_callcenter_agent.perception.intent import fold
        state = await self.runtime.session_state(conversation_id)
        from ecommerce_callcenter_agent.agent.turn_kind import previous_agent_reply
        previous = previous_agent_reply(state or {})
        return await self._voice_drive(conversation_id, incoming, stream, on_event, content=content,
                                       hold_reply=(_callback_in_progress(state)
                                                   or self.store.has_open_callback(conversation_id)
                                                   or _callback_change_text(content)
                                                   or bool(re.search(r"\b(?:goi|hen|lien he)\b", fold(content)))
                                                   or bool(re.search(r"\b(?:goi lai|lich hen)\b", fold(previous)))) )

    async def _voice_drive(self, conversation_id, incoming, stream, on_event, *,
                           hold_reply=False, content="") -> dict:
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
                self._bind_vault(conversation_id)
                if conversation_id not in self._started:
                    history = self.store.list_messages(
                        conversation_id, before_sequence=message["sequence"], limit=1)
                    if history and not await self.runtime.session_state(conversation_id) \
                            and not _standalone_callback(content, has_open_callback=self.store.has_open_callback(conversation_id)):
                        return self.store.finish_message(
                            conversation_id, message["id"], error_code="runtime_session_unavailable")
                    self._started.add(conversation_id)
                response = None
                held_events = []
                async for event in stream(current):
                    if event["type"] == "sentence":
                        if not hold_reply:
                            self.store.add_event(conversation_id, "message_delta", {
                                "message_id": message["id"],
                                "text": self._protected(conversation_id, event["text"])})
                    elif event["type"] == "final":
                        response = event["response"]
                    if hold_reply and event["type"] in ("sentence", "reply_ready", "final"):
                        held_events.append(event)
                    elif on_event is not None:
                        result = on_event(event)
                        if inspect.isawaitable(result):
                            await result
                await self.coordinator.refresh(
                    conversation_id, consume_callbacks=response is not None and response.status == "completed")
                if response is None:
                    return self.store.finish_message(
                        conversation_id, message["id"], error_code="execution_error")
                if response.status == "completed":
                    for event in held_events:
                        if event["type"] == "sentence":
                            self.store.add_event(conversation_id, "message_delta", {
                                "message_id": message["id"],
                                "text": self._protected(conversation_id, event["text"])})
                        if on_event is not None:
                            result = on_event(event)
                            if inspect.isawaitable(result):
                                await result
                    return self.store.finish_message(
                        conversation_id, message["id"],
                        agent_text=self._protected(conversation_id, response.reply))
                if response.status == "staff_owned":
                    return self.store.finish_message(conversation_id, message["id"])
                return self.store.finish_message(
                    conversation_id, message["id"],
                    error_code=response.error.code if response.error else "execution_error")
        except asyncio.CancelledError:
            self.store.finish_message(conversation_id, message["id"], error_code="turn_interrupted")
            raise
        except ChatError as error:
            if error.code == "callback_change_unidentified":
                return self.store.finish_message(
                    conversation_id, message["id"], agent_text=self._protected(
                        conversation_id, "Dạ em chưa xác định được lịch cần đổi. Chị vui lòng nhờ nhân viên kiểm tra giúp ạ."))
            return self.store.finish_message(conversation_id, message["id"], error_code=error.code)
        except Exception:
            return self.store.finish_message(conversation_id, message["id"], error_code="backend_error")

    async def send_staff_message(self, conversation_id: str, *, staff_id: str,
                                 client_message_id: str, content: str) -> dict:
        with self.store.transaction():
            return self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
                sender_type="staff", sender_id=staff_id)["receipt"]

    # ------------------------------------------------------------ lịch hẹn gọi lại

    def conversation_of_callback(self, callback_id: str) -> str | None:
        """Cuộc hẹn này thuộc hội thoại nào, để render trong đúng phạm vi PII của nó."""
        try:
            return self.store.get_callback(callback_id)["conversation_id"]
        except ChatError:
            return None

    def _public_callback(self, callback: dict) -> dict:
        """Một việc cần gọi, kèm đúng những gì người gọi cần biết về khách."""
        conversation = self.store.get_conversation(callback["conversation_id"])
        ref = callback["customer_ref"]
        same_customer = not ref or ref == conversation["customer_ref"]
        result = {key: callback[key] for key in _PUBLIC_CALLBACK}
        result.update(
            channel=conversation["channel"],
            call_date=conversation["call_date"],
            customer_ref=ref or conversation["customer_ref"],
            identity_status=conversation["identity_status"] if same_customer else "unresolved",
            conversation_status=conversation["status"],
            identifiers=conversation["identifiers"] if same_customer else {},
        )
        if same_customer and callback.get("phone_token"):
            result["callback_phone"] = callback["phone_token"]
        return result

    async def list_callbacks(self, *, status: str = "open", after: int = 0, limit: int = 50,
                             conversation_id: str | None = None):
        return [self._public_callback(callback) for callback in
                self.store.list_callbacks(status=status, after=after, limit=limit,
                                          conversation_id=conversation_id)]

    async def list_callback_events(self, *, after_id: int = 0, limit: int = 100):
        return self.store.list_callback_events(after_id=after_id, limit=limit)

    async def get_callback(self, callback_id: str) -> dict:
        callback = self.store.get_callback(callback_id)
        return render_chat_payload(self._public_callback(callback),
                                   self.display_vault(callback["conversation_id"]))

    async def resolve_callback(self, callback_id: str, *, outcome: str, staff_id: str,
                               callback_at: str | None = None, note: str | None = None) -> dict:
        """Nhân viên đã gọi, chưa gặp được, hủy, hay dời sang giờ khác.

        Giờ dời đi qua đúng luật giờ gọi mà tool của Agent dùng, nên một lịch do nhân viên
        đặt lại không thể nằm ngoài giờ làm việc hay trúng ngày nghỉ.
        """
        shifted = move_reason = None
        if outcome == "rescheduled":
            from ecommerce_callcenter_agent.callback_rules import business_now, check_callback_time

            if not callback_at:
                raise ChatError("callback_time_required")
            try:
                decision = check_callback_time(callback_at, now=(self.callback_clock or business_now)())
            except ValueError:
                raise ChatError("invalid_callback_time") from None
            if decision.reason_code == "callback_in_past":
                raise ChatError("callback_in_past")
            move_reason = decision.reason
            callback_at = decision.callback_at
        callback = self.store.resolve_callback(
            callback_id, outcome=outcome, staff_id=staff_id, callback_at=callback_at,
            move_reason=move_reason, note=note)
        return render_chat_payload(self._public_callback(callback),
                                   self.display_vault(callback["conversation_id"]))

    async def list_handoffs(self, *, staff_id: str | None = None, status: str = "queued",
                            after: int = 0, limit: int = 50) -> list:
        return [_public_handoff(handoff) for handoff in
                self.store.list_handoffs(staff_id=staff_id, status=status, after=after, limit=limit)]

    async def get_handoff(self, handoff_id: str) -> dict:
        handoff = self.store.get_handoff(handoff_id)
        return render_chat_payload(_public_handoff(handoff),
                                   self.display_vault(handoff["conversation_id"]))

    async def accept_handoff(self, handoff_id: str, *, staff_id: str) -> dict:
        return _public_handoff(await self.coordinator.accept(handoff_id, staff_id=staff_id))

    async def close_conversation(self, conversation_id: str) -> dict:
        return self._public(await self.coordinator.close(conversation_id))

    async def list_events(self, conversation_id: str, *,
                          after_id: int = 0, limit: int = 100) -> list:
        return self.store.list_events(conversation_id, after_id=after_id, limit=limit)
