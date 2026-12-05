"""Operational chat service used by FastAPI, never by the agent or eval runner."""
from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import re
from collections.abc import Callable

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, CallOpeningRequest
from ecommerce_callcenter_agent.agent.memory import recall_patch
from ecommerce_callcenter_agent.guardrails.output import HIDDEN, display_text, render_chat_payload
from ecommerce_callcenter_agent.guardrails.pii import PIIVault
from .copilot import CopilotMixin
from .coordinator import ConversationCoordinator
from .errors import ChatError
from .store import ChatStore


logger = logging.getLogger(__name__)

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


def _resolve_handoff_product_names(handoff: dict | None) -> dict | None:
    """Resolve catalog SKUs inside a handoff brief projection without mutating stored rows."""
    if not isinstance(handoff, dict):
        return handoff
    brief = handoff.get("brief_snapshot")
    if not isinstance(brief, dict):
        return handoff
    try:
        from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

        resolver = default_resolver()
    except (OSError, ValueError, TypeError, KeyError):
        return handoff

    changed = False
    new_brief = dict(brief)
    advised = new_brief.get("product_advised")
    if isinstance(advised, str) and advised.strip():
        resolved = _product_name(advised, resolver)
        if resolved and resolved != advised:
            new_brief["product_advised"] = resolved
            changed = True
    facts = new_brief.get("facts_confirmed")
    if isinstance(facts, dict):
        new_facts = dict(facts)
        facts_changed = False
        for key in ("product_advised", "product_interest", "variant_sku"):
            val = new_facts.get(key)
            if isinstance(val, str) and val.strip():
                resolved = _variant_or_product_name(val, resolver) if key == "variant_sku" else _product_name(val, resolver)
                if resolved and resolved != val:
                    new_facts[key] = resolved
                    facts_changed = True
        if facts_changed:
            new_brief["facts_confirmed"] = new_facts
            changed = True
    return {**handoff, "brief_snapshot": new_brief} if changed else handoff


def _public_handoff(handoff: dict | None) -> dict | None:
    """Expose local handoff state, not the separate provider submission outcome."""
    if not handoff:
        return None
    public = {key: value for key, value in handoff.items() if key != "provider_status"}
    return _resolve_handoff_product_names(public)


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


def _variant_or_product_name(reference: object, resolver, *, has_provenance: bool = False) -> str | None:
    base = _product_name(reference, resolver, has_provenance=has_provenance)
    if not base or resolver is None or not isinstance(reference, str):
        return base
    variant = resolver.variant(reference.strip())
    if not isinstance(variant, dict):
        return base
    parts: list[str] = []
    if variant.get("size"):
        parts.append(f"Size {variant['size']}")
    if variant.get("color"):
        parts.append(str(variant["color"]))
    return f"{base} ({' · '.join(parts)})" if parts else base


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
        for key in ("product_advised", "product_interest", "variant_sku"):
            fact = facts.get(key)
            if not isinstance(fact, dict):
                continue
            fn = _variant_or_product_name if key == "variant_sku" else _product_name
            name = fn(fact.get("value"), resolver, has_provenance=bool(fact.get("source")))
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


class ChatService(CopilotMixin):
    """Persist chat around the runtime; coordinate from explicit handoff state only."""

    def __init__(self, store: ChatStore, runtime, *, memory=None, callback_clock=None,
                 callback_simulation_now: str | None = None, copilot=None):
        self.store = store
        self.callback_clock = callback_clock
        self.callback_simulation_now = callback_simulation_now
        self.runtime = runtime
        self.memory = memory
        self.copilot = copilot
        self.coordinator = ConversationCoordinator(store, runtime)
        self._locks: dict[str, asyncio.Lock] = {}
        self._copilot_guards: dict[str, object] = {}
        self._copilot_workers: dict[str, asyncio.Task] = {}
        self._started: set[str] = set()
        self._copilot_openings: dict[tuple[str, str], str] = {}
        self._copilot_replies: dict[tuple[str, str], list[str]] = {}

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
            self._copilot_guards.pop(conversation_id, None)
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

    def _display_identity(self, conversation: dict) -> dict:
        vault = self.display_vault(conversation["id"]) or PIIVault()
        raw_phone = (conversation.get("identifiers") or {}).get("phone")
        phone = display_text(raw_phone, vault) if raw_phone else None
        if phone == HIDDEN or not phone:
            phone = None
        name = None
        if conversation.get("identity_status") == "resolved":
            raw_name = conversation.get("customer_name") or conversation.get("latest_handoff_customer_name")
            if isinstance(raw_name, str) and raw_name.strip():
                shown = display_text(raw_name.strip(), vault)
                if shown and shown != HIDDEN:
                    name = shown
        return {"phone": phone, "customer_name": name}

    def _public(self, conversation: dict) -> dict:
        result = {key: conversation[key] for key in _PUBLIC_CONVERSATION}
        handoff = self.store.latest_handoff(conversation["id"])
        result["handoff_status"] = handoff["status"] if handoff else "none"
        result["handoff_id"] = handoff["id"] if handoff else None
        if handoff and not conversation.get("customer_name") and isinstance(handoff.get("brief_snapshot"), dict):
            conversation = {**conversation, "latest_handoff_customer_name": handoff["brief_snapshot"].get("customer_name")}
        result.update(self._display_identity(conversation))
        return result

    async def create_conversation(self, *, channel, call_date, identifiers) -> dict:
        conversation = self.store.create_conversation(
            channel=channel, call_date=call_date, identifiers=identifiers)
        return {"conversation": self._public(conversation)}

    async def get_conversation(self, conversation_id: str) -> dict:
        return self._public(await self.coordinator.refresh(conversation_id))

    async def list_messages(self, conversation_id: str, *, after_sequence: int = 0,
                            limit: int = 50, owner: bool = False, latest: bool = False) -> list:
        """History as a person may read it: stored tokens resolved in their own scope.

        Rendered here rather than only at the HTTP edge, so every consumer of the
        service -- the API, the voice surface, an operator script -- gets the same
        policy and none of them sees the raw token syntax.

        ``owner`` is the customer's own page: the messages they sent come back as they
        typed them. The workspace never passes it.
        """
        return render_chat_payload(
            self.store.list_messages(conversation_id, after_sequence=after_sequence,
                                     limit=limit, latest=latest),
            self.display_vault(conversation_id), owner=owner)

    async def list_conversations(self, *, owner_type=None, status=None, staff_id=None,
                                 before_id=None, limit=50) -> list:
        rows = self.store.list_conversations(
            owner_type=owner_type, status=status, staff_id=staff_id,
            before_id=before_id, limit=limit)
        return [{**{key: row[key] for key in _PUBLIC_CONVERSATION},
                 "handoff_status": row["handoff_status"], "handoff_id": row["handoff_id"],
                 "last_message": row["last_message"], **self._display_identity(row)} for row in rows]

    async def get_staff_context(self, conversation_id: str, *, include_copilot: bool = False) -> dict:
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
        raw_handoff = self.store.latest_handoff(conversation_id)
        public_handoff = _public_handoff(raw_handoff)
        result = {"conversation": self._public(conversation),
                  "handoff": public_handoff,
                  "identity": identity, "memory": memory}
        if (include_copilot and self.copilot is not None and conversation["status"] == "active"
                and conversation["owner_type"] == "staff" and self.conversation_mode(conversation_id) == "copilot"):
            result["copilot"] = await self._build_chat_copilot(
                conversation, identity=identity, memory=memory, raw_handoff=raw_handoff
            )
        return result

    async def send_message(self, conversation_id: str, *,
                           client_message_id: str, content: str) -> dict:
        with self.store.transaction():
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
                sender_type="customer", sender_id=conversation_id)
            current = self.store.get_conversation(conversation_id)
            queued = (incoming["is_new"] and current["owner_type"] == "staff"
                      and self.conversation_mode(conversation_id) == "copilot")
            if queued:
                self.store.enqueue_copilot(conversation_id, incoming["message"], current["version"])
        if queued:
            self.start_copilot_worker(conversation_id)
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
        self.check_copilot_mode(conversation_id)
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
        self.check_copilot_mode(conversation_id)
        with self.store.transaction():
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
                sender_type="customer", sender_id=conversation_id)
            current = self.store.get_conversation(conversation_id)
            queued = (incoming["is_new"] and current["owner_type"] == "staff"
                      and self.conversation_mode(conversation_id) == "copilot")
            if queued:
                self.store.enqueue_copilot(conversation_id, incoming["message"], current["version"])
        if queued:
            self.start_copilot_worker(conversation_id)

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

    def _copilot_product_name(self, sku: str | None) -> str | None:
        if not sku:
            return None
        try:
            from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

            return _product_name(sku, default_resolver())
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _copilot_alert_fields(self, alert) -> dict:
        fields = alert.as_fields()
        name = self._copilot_product_name(alert.sku)
        if name:
            fields["product_name"] = name
        return fields

    async def _chat_context_sku(self, conversation_id: str, messages: list[dict] | None = None,
                                handoff_brief: dict | None = None) -> str | None:
        if self.copilot is None:
            return None
        rows = messages if messages is not None else await self.list_messages(conversation_id, limit=30, latest=True)
        for m in reversed(rows):
            text = m.get("content") or ""
            skus = self.copilot.products(text)
            if skus:
                return skus[0]
        if isinstance(handoff_brief, dict):
            for key in ("product_advised",):
                val = handoff_brief.get(key)
                if isinstance(val, str) and val.strip():
                    skus = self.copilot.products(val)
                    return skus[0] if skus else val.strip()
            facts = handoff_brief.get("facts_confirmed")
            if isinstance(facts, dict):
                for key in ("product_advised", "product_interest"):
                    val = facts.get(key)
                    if isinstance(val, str) and val.strip():
                        skus = self.copilot.products(val)
                        return skus[0] if skus else val.strip()
        return None

    async def _build_chat_copilot(self, conversation: dict, *, identity: dict, memory: dict,
                                  raw_handoff: dict | None) -> dict:
        cid = conversation["id"]
        call_date = conversation["call_date"]
        messages = await self.list_messages(cid, limit=30, latest=True)
        vault = self.display_vault(cid)
        rendered_ho = render_chat_payload(raw_handoff, vault) if raw_handoff else None
        hb = (rendered_ho.get("brief_snapshot") if isinstance(rendered_ho, dict) else None) or {}
        staff_ctx = {"identity": identity, "memory": memory, "handoff": rendered_ho}
        turns = [
            {
                "speaker": "customer" if m["sender_type"] == "customer"
                else "staff" if m["sender_type"] == "staff" else "bot",
                "text": m.get("content") or "",
            }
            for m in messages
            if m.get("sender_type") in ("customer", "agent", "staff") and (m.get("content") or "").strip()
        ]
        who = "anh/chị"
        cname = hb.get("customer_name") or self._public(conversation).get("customer_name")
        if isinstance(cname, str) and cname.strip() and cname.strip() != HIDDEN and not cname.startswith("["):
            who = cname.strip()

        ho_key = (cid, str((raw_handoff or {}).get("id") or "none"))
        opening = self._copilot_openings.get(ho_key)
        if opening is None:
            try:
                opening = await asyncio.wait_for(
                    self.copilot.suggest_opening(
                        who=who,
                        call_date=call_date,
                        handoff_brief=hb,
                        staff_context=staff_ctx,
                        transcript_turns=turns,
                        product_name_fn=self._copilot_product_name,
                    ),
                    timeout=5.5,
                )
            except Exception:
                from ecommerce_callcenter_agent.voice.copilot import compose_opening_suggestion

                opening = compose_opening_suggestion(
                    who=who,
                    handoff_brief=hb,
                    staff_context=staff_ctx,
                    transcript_turns=turns,
                    product_name_fn=self._copilot_product_name,
                )
            if opening:
                self._copilot_openings[ho_key] = opening

        context_sku = await self._chat_context_sku(cid, messages=messages, handoff_brief=hb)
        alerts_out: list[dict] = []
        seen_alerts: set[tuple[str, str | None, int]] = set()
        customer_msgs = [m for m in messages if m.get("sender_type") == "customer"]
        staff_msgs = [m for m in messages if m.get("sender_type") == "staff"]
        review_ids = {m["id"] for m in [*customer_msgs[-3:], *staff_msgs[-3:]]}

        async def check_message(index, message):
            speaker = message["sender_type"]
            sku = context_sku if speaker == "customer" else await self._chat_context_sku(
                cid, messages=messages[:index + 1], handoff_brief=hb)
            try:
                alerts = await asyncio.wait_for(
                    self.copilot.check(
                        message.get("content") or "",
                        call_date=call_date,
                        context_sku=sku,
                        report_unverified=False,
                        allow_questions=speaker == "customer",
                    ),
                    timeout=3.0,
                )
            except Exception:
                alerts = []
            return message, alerts

        checked = await asyncio.gather(*(check_message(index, m)
                                         for index, m in enumerate(messages) if m["id"] in review_ids))
        for message, alerts in reversed(checked):
            speaker = message["sender_type"]
            for alert in reversed(alerts):
                sig = (speaker, alert.sku, alert.said)
                if sig in seen_alerts:
                    continue
                seen_alerts.add(sig)
                alerts_out.append({
                    "turn_id": message["id"],
                    "speaker": speaker,
                    **self._copilot_alert_fields(alert),
                })

        suggestions_out: list[dict] = []
        non_sys = [m for m in messages if m.get("sender_type") in ("customer", "agent", "staff")]
        last_customer = customer_msgs[-1] if customer_msgs else None
        # Suggest reply whenever customer spoke last (or is waiting right after bot handoff message)
        should_suggest = bool(
            last_customer and (
                non_sys[-1]["sender_type"] == "customer"
                or (non_sys[-1]["sender_type"] == "agent" and conversation["owner_type"] in ("queue", "staff"))
            )
        )
        if should_suggest and last_customer is not None and self.conversation_mode(cid) != "copilot":
            rep_key = (cid, str(last_customer["id"]))
            cached = self._copilot_replies.get(rep_key)
            if cached is None:
                try:
                    quotes = await asyncio.wait_for(
                        self.copilot.suggest_reply(
                            last_customer.get("content") or "",
                            call_date=call_date,
                            context_sku=context_sku,
                            handoff_brief=hb,
                            staff_context=staff_ctx,
                            transcript_turns=turns,
                        ),
                        timeout=5.5,
                    )
                except Exception:
                    quotes = []
                cached = []
                for sku, price in quotes:
                    name = (self._copilot_product_name(sku) or sku) if sku else None
                    txt = f"Giá hiện hành của {name} là {price}." if name else price
                    if txt and txt not in cached:
                        cached.append(txt)
                self._copilot_replies[rep_key] = cached
            suggestions_out = [{"turn_id": last_customer["id"], "text": t} for t in cached]

        return {
            "opening": opening or "",
            "alerts": alerts_out[:3][::-1],
            "suggestions": suggestions_out[:3],
        }

    async def send_staff_message(self, conversation_id: str, *, staff_id: str,
                                 client_message_id: str, content: str,
                                 force: bool = False, suggestion_id: str | None = None,
                                 suggestion_revision: int | None = None,
                                 warning_token: str | None = None, check_only: bool = False) -> dict:
        from ecommerce_callcenter_agent.agent.copilot import blocking, check_reply
        from ecommerce_callcenter_agent.chat.copilot import price_patch

        conversation = self.require_copilot_staff(conversation_id, staff_id)
        copilot_mode = self.conversation_mode(conversation_id) == "copilot"
        protected = self._protected(conversation_id, content)
        existing = self.store.message_by_client_id(conversation_id, client_message_id)
        reference = self.store.copilot_turn(conversation_id, suggestion_id) if suggestion_id else None
        if reference and reference["owner_version"] != conversation["version"]:
            reference = None
        from ecommerce_callcenter_agent.voice.copilot import Copilot

        verified_quotes = {}
        alerts = []
        # Retrying still goes through begin_message, which compares the original sender and content.
        if not existing and (copilot_mode or not force):
            if self.copilot is not None and conversation["owner_type"] == "staff":
                raw_ho = self.store.latest_handoff(conversation_id)
                hb = raw_ho.get("brief_snapshot") if raw_ho else None
                context_sku = await self._chat_context_sku(conversation_id, handoff_brief=hb)
                try:
                    checked = await asyncio.wait_for(self.copilot.check(
                        content, call_date=conversation["call_date"], context_sku=context_sku,
                        report_unverified=False, **({"verified_quotes": verified_quotes}
                                              if isinstance(self.copilot, Copilot) else {})), timeout=3.0)
                except Exception:
                    checked = []
                for alert in checked:
                    fields = self._copilot_alert_fields(alert)
                    fields["patch"] = price_patch(content, alert)
                    alerts.append(fields)
            if copilot_mode:
                state = self._check_state(await self.runtime.session_state(conversation_id))
                state["tool_calls"] = [*(state.get("tool_calls") or []),
                                       *({"name": "pricing.get_quote", "result": quote}
                                         for quote in verified_quotes.values())]
                findings = check_reply(content, state)
                if blocking(findings):
                    alerts.extend({"rule": f["label"], "detail": f["detail"]}
                                  for f in findings if f["severity"] == "error")
        token = hashlib.sha256(json.dumps(
            [conversation_id, conversation["version"], staff_id, client_message_id, content, alerts],
            sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if check_only:
            return {"sent": False, "alerts": alerts, "warning_token": token}
        if alerts and not (force and copilot_mode and warning_token == token):
            return {"status": "held", "sent": False, "alerts": alerts, "warning_token": token}
        with self.store.transaction():
            current = self.require_copilot_staff(conversation_id, staff_id)
            if not existing and (current["version"] != conversation["version"] or
                                 self.conversation_mode(conversation_id) != ("copilot" if copilot_mode else "auto")):
                raise ChatError("staff_not_assigned")
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id, content=protected,
                sender_type="staff", sender_id=staff_id,
                in_reply_to=reference["message_id"] if reference else None)
            latest = self.store.copilot_turn(conversation_id) if copilot_mode else None
            if incoming["is_new"] and reference:
                payload = reference["payload"]
                suggested = payload.get("variants", {}).get(str(suggestion_revision))
                if suggested is None:
                    suggested = payload.get("suggested") or ""
                action_feedback = [
                    {"name": action["name"],
                     "decision": ("rejected" if not entry["decision"]["approve"]
                                  else "edited" if action["id"] in entry["decision"]["edits"] else "approved")}
                    for entry in payload.get("action_log", []) for action in entry["actions"]
                ]
                self.store.record_copilot_feedback(
                    conversation_id, turn_id=reference["message_id"], author=staff_id, data={
                        "copilot": {"suggested": suggested, "edited": protected.strip() != suggested.strip(),
                                    "acknowledged": bool(alerts), "rewrites": reference["payload"].get("rewrites", 0),
                                    "staff_message_id": incoming["message"]["id"],
                                    "suggestion_revision": suggestion_revision, "actions": action_feedback}})
            if incoming["is_new"] and latest and latest["status"] == "ready":
                self.store.advance_copilot(latest, "sent", latest["payload"])
        record = getattr(self.runtime, "record_staff_reply", None)
        if incoming["is_new"] and record is not None and copilot_mode:
            # Persist the real reply first. Drafting imports it from the transcript as well.
            try:
                await record(conversation_id, {**incoming["message"], "content": content},
                             draft_turn_id=(latest["message_id"] if latest else None))
            except Exception as exc:
                logger.error("Staff reply history sync failed: %s", type(exc).__name__)
        return incoming["receipt"]

    # ------------------------------------------------------------ lịch hẹn gọi lại

    def conversation_of_callback(self, callback_id: str) -> str | None:
        """Cuộc hẹn này thuộc hội thoại nào, để render trong đúng phạm vi PII của nó."""
        try:
            return self.store.get_callback(callback_id)["conversation_id"]
        except ChatError:
            return None

    # ------------------------------------------------------------ address change requests

    _ADDRESS_FIELDS = ("id", "conversation_id", "order_id", "address", "status", "staff_id",
                       "note", "created_at", "decided_at")

    async def list_address_requests(self, *, status: str = "pending") -> list[dict]:
        return [{**{key: row[key] for key in self._ADDRESS_FIELDS}, "channel": row["channel"],
                 "customer_name": row["customer_name"], "identifiers": row["identifiers"]}
                for row in self.store.list_address_requests(status=status)]

    def conversation_of_address_request(self, request_id: str) -> str | None:
        try:
            return self.store.get_address_request(request_id)["conversation_id"]
        except ChatError:
            return None

    async def decide_address_request(self, request_id: str, *, approve: bool, staff_id: str,
                                     note: str | None = None) -> dict:
        """Tell the customer only after the commerce provider has applied the address."""
        current = self.store.get_address_request(request_id)
        address = self._display(current["conversation_id"], current["address"])
        if approve:
            if current["status"] == "confirmed":
                return {key: current[key] for key in self._ADDRESS_FIELDS}
            from ecommerce_callcenter_agent.tools.mcp_client import TrustedContext

            crm = getattr(getattr(self.runtime, "context", None), "crm_client", None)
            if crm is None:
                raise ChatError("backend_unavailable")
            current = self.store.claim_address_application(request_id)
            if current["status"] == "confirmed":
                return {key: current[key] for key in self._ADDRESS_FIELDS}
            if not address.strip() or HIDDEN in address:
                self.store.clear_failed_address_application(request_id)
                raise ChatError("address_application_rejected")
            args = {"order_id": current["order_id"], "address": address, "idempotency_key": request_id}
            if current["provider_request_id"]:
                args["request_id"] = current["provider_request_id"]
            receipt = await crm.call_tool("order_confirm_address", args,
                                          trusted_context=TrustedContext("staff approved a stored address request"))
            data = receipt.data if isinstance(receipt.data, dict) else {}
            if not receipt.ok or data.get("status") != "applied" or data.get("order_id") != current["order_id"] \
                    or data.get("address") != address:
                if getattr(receipt.error, "kind", None) in {"validation", "business"} or data.get("error"):
                    self.store.clear_failed_address_application(request_id)
                    raise ChatError("address_application_rejected")
                raise ChatError("address_application_pending")
        notice = (f"Dạ, shop đã xác nhận đổi địa chỉ giao đơn {current['order_id']} sang {address} ạ."
                  if approve else
                  f"Dạ, shop chưa đổi được địa chỉ giao đơn {current['order_id']} theo yêu cầu"
                  + (f" ({note.strip()})" if note and note.strip() else "")
                  + ", nhân viên sẽ liên hệ lại với mình ạ.")
        decided = self.store.decide_address_request(request_id, approve=approve, staff_id=staff_id,
                                                    note=note, notice=notice, provider_applied=approve)
        if approve:
            self._remember_confirmed_address(decided, address)
        return {key: decided[key] for key in self._ADDRESS_FIELDS}

    def _remember_confirmed_address(self, request: dict, address: str) -> None:
        """Hồ sơ khách (bộ nhớ) nhận địa chỉ mới sau khi nhân viên xác nhận.

        Ghi như lời khách đã nói ở lượt gửi yêu cầu: cùng đường admission với mọi fact khác.
        Lỗi ở bộ nhớ không làm hỏng quyết định đã lưu.
        """
        if self.memory is None or not getattr(self.memory, "enabled", False):
            return
        conversation = self.store.get_conversation(request["conversation_id"])
        if conversation["identity_status"] != "resolved" or not conversation["customer_ref"]:
            return
        try:
            from ecommerce_callcenter_agent.memory.admission import SessionSubject
            from ecommerce_callcenter_agent.memory.models import ConfirmationStatus, MemoryCandidate
            from ecommerce_callcenter_agent.memory.sources import TurnSource

            source = TurnSource(business_session_ref=conversation["id"],
                                source_turn_ref=request["turn_id"],
                                call_date=self.memory.clock(conversation["call_date"]).call_date)
            candidate = MemoryCandidate(
                candidate_id=f"address-request-{request['id']}", target="profile_fact",
                canonical_key="logistics.address", value=address,
                proposed_confirmation=ConfirmationStatus.STATED,
                provenance=source.speech(None), times=source.times(), actor_kind="customer")
            result = self.memory.write_engine(conversation["call_date"]).write_turn(
                candidates=[candidate], source=source,
                subject=SessionSubject(status="resolved", customer_ref=conversation["customer_ref"]))
            if not any(outcome.committed for outcome in result.outcomes):
                logger.warning("confirmed address not stored in memory: %s",
                               [outcome.reason_code for outcome in result.outcomes])
        except Exception as exc:  # noqa: BLE001
            logger.warning("confirmed address memory write failed: %s", type(exc).__name__)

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
        self._copilot_guards.pop(conversation_id, None)
        self.store.invalidate_copilot(conversation_id)
        # Ending the call drops a copilot draft that was never sent.
        await self.copilot_discard_pending(conversation_id)
        return self._public(await self.coordinator.close(conversation_id))

    async def list_events(self, conversation_id: str, *,
                          after_id: int = 0, limit: int = 100) -> list:
        return self.store.list_events(conversation_id, after_id=after_id, limit=limit)
