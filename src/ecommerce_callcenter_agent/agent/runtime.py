"""Run the chat graph using LangGraph checkpoints keyed by session ID."""
import asyncio
import logging
import os
import re
import time
import traceback


from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Overwrite

from ecommerce_callcenter_agent.agent.contracts import (
    AgentRequest, AgentResponse, CallOpeningRequest, Error, PerceptionResult,
    TrustedContinuationRequest,
)
from ecommerce_callcenter_agent.agent.harness import build_graph
from ecommerce_callcenter_agent.agent.context import LLMContext, SessionTrust
from ecommerce_callcenter_agent.agent.state import (
    AgentState, initial_identity, initial_orchestration, initial_retrieval_context,
)
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.memory import capture_trace
from ecommerce_callcenter_agent.perception.pipeline import prepare_text, run_pipeline


from ecommerce_callcenter_agent.guardrails.input import (
    admit_turn, mask_input, prepare_request, turn_conflicts, validate_turn_timeout,
)
from ecommerce_callcenter_agent.guardrails.output import render_output, owner_decision, validate_output
from ecommerce_callcenter_agent.guardrails.action import execution_allowed, remaining_time
from ecommerce_callcenter_agent.guardrails.result import check_result

logger = logging.getLogger("uvicorn.error")


class CopilotPaused(BaseException):
    """A copilot draft stopped at ``confirm``: a write tool waits for the staff member.

    A ``BaseException`` so the turn's failure path (which restores the checkpoint) does not
    treat the pause as an error: the pending proposal must stay in the checkpoint.
    """

    def __init__(self, actions: list[dict]):
        super().__init__("copilot_paused")
        self.actions = actions


def _interrupt_actions(snapshot) -> list[dict]:
    for task in getattr(snapshot, "tasks", ()) or ():
        for item in getattr(task, "interrupts", ()) or ():
            value = getattr(item, "value", None)
            if isinstance(value, dict) and value.get("kind") == "action":
                return list(value.get("actions") or [])
    return []

#: Pure social/greeting/farewell utterances that carry no slots, blockers or objections.
_TRIVIAL_SOCIAL_PERCEPTION = re.compile(
    r"^(?:da|vang|ok|oke|okay|u|um|roi|thoi|chao|alo|cam on|tks|thanks|tam biet|bye)"
    r"(?:\s+(?:anh|chi|em|shop|ban|co|chu|bac|minh|nha|nhe|a|nhieu|lam|nua|thoi|cam on|"
    r"chao|tam biet|hen|nhen|luon|di|nhi|ha|nhe))*$"
)


def _needs_llm_perception(text: str | None) -> bool:
    """Skip background LLM extraction only for bare social greetings/farewells."""
    if not text or "?" in text or any(ch.isdigit() for ch in text) or "[[" in text:
        return True
    from ecommerce_callcenter_agent.perception.accents import fold

    folded = " ".join(re.findall(r"[a-z]+", fold(text).lower()))
    if not folded or len(folded.split()) > 8:
        return True
    return _TRIVIAL_SOCIAL_PERCEPTION.fullmatch(folded) is None


def _recovered_turn_reply(streamed_sentences: list[str], executed_calls: list[dict]) -> str | None:
    """Truthful customer reply when a turn fails late after streaming or a committed write."""
    by_name: dict[str, dict] = {}
    for trace in executed_calls or []:
        if not isinstance(trace, dict) or not isinstance(trace.get("name"), str):
            continue
        res = trace.get("result")
        if isinstance(res, dict) and not res.get("error") and res.get("ok") is not False:
            by_name[trace["name"]] = res
    if streamed_sentences:
        reply = " ".join(s.strip() for s in streamed_sentences if s and s.strip())
        if "handoff.transfer" in by_name and not re.search(
                r"chuyển.*(?:nhân viên|bộ phận|dược sĩ|chuyên|phụ trách|hỗ trợ)", reply, re.I):
            reply = (reply + " Dạ em đã gửi yêu cầu chuyển nhân viên phụ trách hỗ trợ tiếp cho mình ạ.").strip()
        return reply or None
    if "handoff.transfer" in by_name and by_name["handoff.transfer"].get("ticket_id"):
        return "Dạ em đã chuyển yêu cầu của mình cho nhân viên phụ trách, nhân viên sẽ liên hệ lại mình sớm ạ."
    if "order.create" in by_name and by_name["order.create"].get("order_id"):
        order = by_name["order.create"]
        oid = order["order_id"]
        if order.get("payment_status") == "awaiting_payment":
            return f"Dạ em đã lên đơn {oid}. Đơn đang chờ thanh toán trước khi giao ạ."
        return f"Dạ em đã lên đơn {oid} thành công ạ, bên em sẽ sớm liên hệ xác nhận giao hàng với mình nhé."
    if "order.update" in by_name and by_name["order.update"].get("order_id"):
        update = by_name["order.update"]
        oid, status = update["order_id"], update.get("status")
        if status == "requested":
            return f"Dạ em đã gửi yêu cầu đổi địa chỉ cho đơn {oid}. Nhân viên sẽ kiểm tra trước khi cập nhật ạ."
        if status == "request_accepted":
            return f"Dạ em đã ghi nhận yêu cầu đổi trả cho đơn {oid}. Yêu cầu đang chờ xử lý ạ."
        if status == "pickup_scheduled":
            return f"Dạ hệ thống đã ghi lịch nhận lại hàng cho đơn {oid} ạ."
        if status in {"updated", "completed"}:
            return f"Dạ em đã cập nhật đơn {oid} theo yêu cầu của mình rồi ạ."
    if "schedule.callback" in by_name and by_name["schedule.callback"].get("callback_at"):
        at = by_name["schedule.callback"]["callback_at"]
        return f"Dạ em đã đặt lịch gọi lại hỗ trợ mình vào {at} ạ."
    return None


class AgentRuntime:
    def __init__(self, client: LLMClient, model: str = "fast", *, crm_client=None,
                 rag_client=None, memory=None, policy_search=None,
                 improvement_service=None,
                 follow_improvement_releases: bool = False,
                 require_checkout_readback: bool = False,
                 turn_timeout: float = 8.0) -> None:
        self.checkpointer = InMemorySaver()
        self._timelines: dict[str, dict] = {}
        self.graph = build_graph(self.checkpointer)
        #: C.6: same checkpointer, plus ``confirm`` before write tools. Only copilot calls use it.
        self.copilot_graph = build_graph(self.checkpointer, copilot=True)
        #: Memory writes of copilot drafts, held until the staff member sends the reply.
        self._copilot_deferred: dict[str, tuple[dict, asyncio.Task | None]] = {}
        self._copilot_extraction: dict[str, asyncio.Task | None] = {}
        # memory defaults to None: an agent with no long-term memory is the evaluation's
        # baseline condition, so it must be the default rather than a disabled special case.
        self.context = LLMContext(client=client, model=model, crm_client=crm_client,
                                  rag_client=rag_client, memory=memory,
                                  policy_search=policy_search,
                                  require_checkout_readback=require_checkout_readback,
                                  improvement_service=improvement_service,
                                  improvement_release_id=(improvement_service.release_id
                                      if improvement_service is not None else None))
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._trust: dict[str, SessionTrust] = {}
        self._follow_improvement_releases = follow_improvement_releases
        self._session_improvement: dict[str, object] = {}
        self._improvement_tasks: set[asyncio.Task] = set()
        # Chat accounts linked to the phone a customer confirmed on that chat. Kept only when
        # long-term memory is wired: the memory-less baseline must not remember callers.
        self._channel_links: dict[tuple[str, str], tuple[str, str]] = {}
        self._session_channels: dict[str, dict[str, str]] = {}
        self._owner_updates: dict[str, tuple[str, int]] = {}
        #: The memory write of a session's last turn, still running after its reply went out.
        #: Anything that reads what memory holds for that session waits for it first.
        self._memory_tasks: dict[str, asyncio.Task] = {}
        validate_turn_timeout(turn_timeout)
        self.turn_timeout = turn_timeout

    async def set_owner(self, session_id: str, owner: str) -> None:
        """Trusted coordinator takeover, including while a model call is in flight.

        The authority lives outside a running graph's checkpoint branch so that
        its later commit cannot undo the takeover. This is process-local only.
        """
        if not owner.strip():
            raise ValueError("Owner must not be blank")
        epoch = self._owner_updates.get(session_id, ("agent", 0))[1] + 1
        self._owner_updates[session_id] = (owner, epoch)
        config = {
            "configurable": {
            "thread_id": session_id,
            },

            # LangSmith Tracing
            "run_name": "ecommerce-callcenter-agent",

            "tags": ["dev", "callcenter"],

            "metadata": {
                "session_id": session_id,
                "thread_id": session_id,
            },
        }
        state = (await self.graph.aget_state(config)).values
        if state:
            config["metadata"]["turn_id"] = state["turn_id"]
            await self.graph.aupdate_state(config, {"owner": owner,
                "version": state["version"] + 1}, as_node="orchestrator")

    async def run(self, request: AgentRequest, *,
                  perceive_only: bool = False) -> AgentResponse | PerceptionResult:
        """Run perception then the agent, or evaluate perception in isolation.

        Perception-only runs return the extraction directly, propagate pipeline errors,
        and do not read or write session checkpoints, replay records, or memory.
        """
        request, fingerprint = prepare_request(request)
        if perceive_only:
            trust = SessionTrust()
            for key, value in request.identifiers.items():
                trust.vault.token(value, {"phone": "PHONE", "zalo_id": "ZALO", "fb_id": "FB"}[key])
            message = HumanMessage(
                content=mask_input(trust.vault, request.message,
                                   spoken=request.spoken()),
                id=f"human:{request.turn_id}",
                additional_kwargs={"turn_id": request.turn_id},
            )
            async with asyncio.timeout(self.turn_timeout):
                return await run_pipeline(
                    [message], request.turn_id, request.call_date,
                    channel=request.channel, spoken=request.spoken(), vault=trust.vault,
                    client=self.context.client, model=self.context.model,
                )
        lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
        async with lock:
            return await self._run_turn(request, fingerprint)

    async def continue_session(self, session_id: str, turn_id: str,
                               call_date: str) -> AgentResponse:
        """Run a trusted continuation from checkpointed conversation, without customer input."""
        from hashlib import sha256
        import json

        request = TrustedContinuationRequest(
            session_id=session_id, turn_id=turn_id, channel="other",
            call_date=call_date, identifiers={})
        lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
        async with lock:
            config = {"configurable": {"thread_id": request.session_id}}
            state = (await self.graph.aget_state(config)).values
            if not state:
                raise ValueError("Cannot continue a session without a checkpoint")
            if request.call_date != state["call_date"]:
                raise ValueError("Continuation date must match the checkpointed call date")
            request = TrustedContinuationRequest(
                session_id=request.session_id, turn_id=request.turn_id,
                channel=state["channel"], call_date=request.call_date, identifiers={})
            fingerprint = sha256(json.dumps({
                "kind": "trusted_continuation", "session_id": session_id,
                "turn_id": turn_id, "call_date": call_date,
            }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            return await self._run_turn(request, fingerprint, continuation=True)

    async def run_stream(self, request: AgentRequest):
        """Like ``run``, but yields what happens on the way.

        Events are dicts: ``first_token``, ``sentence`` (already rendered for the customer),
        ``reply_ready`` (the validated reply, before memory is written) and finally ``final``
        carrying the ``AgentResponse``. A failure inside the turn is re-raised here.
        """
        request, fingerprint = prepare_request(request)
        queue: asyncio.Queue = asyncio.Queue()

        async def work() -> None:
            try:
                lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
                async with lock:
                    response = await self._run_turn(request, fingerprint, emit=queue.put)
                await queue.put({"type": "final", "response": response})
            except BaseException as exc:   # handed to the consumer, which re-raises it
                await queue.put({"type": "error", "error": exc})

        task = asyncio.create_task(work())
        try:
            while True:
                event = await queue.get()
                if event["type"] == "error":
                    raise event["error"]
                yield event
                if event["type"] == "final":
                    break
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def open_call_stream(self, request: CallOpeningRequest):
        """The opening of a call, before the customer has said anything; yields like ``run_stream``.

        Identity, retrieval and the Call Brief run as in any turn, so the agent greets a returning
        customer with what they were told before. The turn adds no customer message to the history
        and perceives nothing. Kept apart from ``run_stream`` so a chat turn takes none of this path.
        """
        from hashlib import sha256
        import json

        request = CallOpeningRequest.model_validate(request).model_copy(deep=True)
        fingerprint = sha256(json.dumps(
            {"kind": "call_opening", **request.model_dump(mode="json")},
            sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        queue: asyncio.Queue = asyncio.Queue()
        brief_ack = asyncio.Event()

        async def work() -> None:
            try:
                lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
                async with lock:
                    response = await self._run_turn(request, fingerprint, opening=True,
                                                    emit=queue.put, brief_ack=brief_ack)
                await queue.put({"type": "final", "response": response})
            except BaseException as exc:   # handed to the consumer, which re-raises it
                await queue.put({"type": "error", "error": exc})

        task = asyncio.create_task(work())
        try:
            while True:
                event = await queue.get()
                if event["type"] == "error":
                    raise event["error"]
                if event["type"] == "brief_ready":
                    try:
                        yield event
                    finally:
                        brief_ack.set()
                else:
                    yield event
                if event["type"] == "final":
                    break
        finally:
            brief_ack.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _run_turn(self, request: AgentRequest | TrustedContinuationRequest | CallOpeningRequest,
                        fingerprint: str, *, continuation: bool = False, opening: bool = False,
                        emit=None, brief_ack: asyncio.Event | None = None,
                        copilot: bool = False, staff_guard=None, copilot_history=()) -> AgentResponse:

        self.context.used_exemplar_ids.clear()
        # Every model and tool call of this turn, timed (read back with turn_timeline).
        from ecommerce_callcenter_agent.agent import timeline

        self._timelines[request.session_id] = timeline.start()
        watcher = asyncio.create_task(timeline.watch_loop())
        try:
            return await self._run_turn_body(request, fingerprint, continuation=continuation,
                                             opening=opening, emit=emit, brief_ack=brief_ack,
                                             copilot=copilot, staff_guard=staff_guard,
                                             copilot_history=copilot_history)
        finally:
            watcher.cancel()

    async def _run_turn_body(self, request: AgentRequest | TrustedContinuationRequest | CallOpeningRequest,
                             fingerprint: str, *, continuation: bool = False, opening: bool = False,
                             emit=None, brief_ack: asyncio.Event | None = None,
                             copilot: bool = False, staff_guard=None, copilot_history=()) -> AgentResponse:
        from ecommerce_callcenter_agent.agent import timeline

        # A continuation and a call opening both have no customer words this turn.
        no_input = continuation or opening

        # The previous turn's memory write must land before this turn reads the checkpoint.
        # With a person on the line it finished while they were speaking.
        began = time.perf_counter()
        await self.flush_memory(request.session_id)
        timeline.record("flush_memory", began=began)

        config = {"configurable": {"thread_id": request.session_id}, "recursion_limit": 64}
        snapshot = await self.graph.aget_state(config)
        state = snapshot.values if snapshot.values else AgentState(
            session_id=request.session_id, turn_id=request.turn_id, channel=request.channel,
            call_date=request.call_date, identity=initial_identity(),
            owner="agent", version=0, stage="S1", messages=[],
            retrieval_context=initial_retrieval_context(), orchestration=initial_orchestration(),
            working_slots={}, confirmed_slots={}, pending_items=[], profile_update=None,
            deferred_candidates=[], cart=[], quote_snapshot=None,
            tool_calls=[], final_response=None, turn_results={})
        if copilot_history:
            await self._record_staff_history(request.session_id, copilot_history, initial=state)
            state = (await self.graph.aget_state(config)).values or state
        if turn_conflicts(state, request.turn_id, fingerprint):
            return AgentResponse(session_id=request.session_id, turn_id=request.turn_id, status="failed",
                reply=None, identity_status=state["identity"]["status"], stop_reason="error",
                tool_calls=[], error=Error(code="turn_conflict",
                message="Turn ID đã được dùng với nội dung khác.", source="harness"))
        trust = self._trust.setdefault(request.session_id, SessionTrust())
        owner, owner_epoch = self._owner_updates.get(request.session_id, (state["owner"], 0))
        supplied = dict(request.identifiers)
        channels = {kind: value for kind, value in supplied.items() if kind != "phone"}
        if channels:
            self._session_channels.setdefault(request.session_id, {}).update(channels)
        if self.context.memory is not None and channels and "phone" not in supplied \
                and "phone" not in trust.identifiers:
            linked = {self._channel_links[(kind, value)][0] for kind, value in channels.items()
                      if (kind, value) in self._channel_links}
            if len(linked) == 1:
                # The host already knows this chat account belongs to a confirmed phone.
                supplied["phone"] = linked.pop()
        speaker_changed = bool(re.search(
            r"(?i)(?:tôi|mình|em|anh|chị)\s+(?:là người khác|không phải người (?:vừa|lúc nãy))"
            r"|(?:đổi|chuyển)\s+người\s+(?:nói|liên hệ)|người khác\s+(?:đang|dùng|nói)",
            "" if no_input else request.message))
        old_identifiers = trust.identifiers
        identifiers_changed = bool(old_identifiers and any(
            key not in old_identifiers or old_identifiers[key] != value
            for key, value in supplied.items()))
        conflicting_identifiers = any(
            key in old_identifiers and old_identifiers[key] != value
            for key, value in supplied.items())
        # Adding another identifier can resolve this same speaker (or narrow an
        # ambiguous match). Only a speaker signal or a conflicting value is a boundary;
        # a later successful CRM result for a different customer invalidates context in
        # identity_node, after CRM has actually established that change.
        boundary = speaker_changed or conflicting_identifiers
        if boundary:
            trust.vault.clear()
        if speaker_changed:
            trust.identifiers = {}
        replace_not_found_identifier = bool(
            supplied and trust.identity
            and trust.identity.identity_status == "not_found"
            and identifiers_changed and not conflicting_identifiers)
        if supplied:
            trust.request_phone = request.identifiers.get("phone") or trust.request_phone
            if speaker_changed or conflicting_identifiers or replace_not_found_identifier:
                trust.identifiers = supplied
            else:
                trust.identifiers = {**trust.identifiers, **supplied}
        masked_identifiers = {
            f"{key}_ref": trust.vault.token(value, {"phone": "PHONE", "zalo_id": "ZALO", "fb_id": "FB"}[key])
            for key, value in trust.identifiers.items()
        }
        previous_identity = state["identity"]
        input_revision = previous_identity["input_revision"] + int(
            masked_identifiers != previous_identity["identifiers"])
        if boundary:
            trust.lookup_key = None
            trust.session_request = None
            if snapshot.values:
                update = invalidate_private_context(state, request.turn_id)
                update["stage"] = "S1"
                update["stage_flags"] = []
                update["resume_stage"] = None
                update["identity"] = {
                    **initial_identity(input_revision), "identifiers": masked_identifiers,
                }
                await self.graph.aupdate_state(config, update, as_node="orchestrator")
                state = (await self.graph.aget_state(config)).values
        if masked_identifiers != state["identity"]["identifiers"]:
            state = {**state, "identity": {
                **state["identity"], "identifiers": masked_identifiers,
                "input_revision": input_revision,
            }}
        if state["owner"] != owner:
            state = {**state, "owner": owner}
        staff_copilot = copilot and owner == "staff" and staff_guard is not None
        expected_owner = "staff" if staff_copilot else "agent"
        admission = admit_turn(state, request.turn_id, fingerprint,
                               expected_owner if not staff_copilot else "agent")
        if not staff_copilot and owner != "agent":
            admission = "staff_owned"
        if os.getenv("API_INPUT_GUARD_DEBUG", "").strip() == "1":
            logger.info(
                "Input Guard: admission=%s; SessionTrust: identity_status=%s, "
                "identifier_types=%s, identifier_tokens=%s, boundary_changed=%s",
                admission, state["identity"]["status"], sorted(supplied),
                sorted(masked_identifiers.values()), boundary,
            )
        if admission == "staff_owned":
            # Check before replay too: an old AI reply must not be replayed after takeover.
            await self.graph.aupdate_state(config, {
                "turn_id": request.turn_id, "channel": request.channel, "call_date": request.call_date,
                "final_response": None,
                "messages": [] if no_input else [HumanMessage(
                    content=mask_input(trust.vault, request.message,
                                       spoken=request.spoken()),
                    id=f"human:{request.turn_id}", additional_kwargs={
                        "turn_id": request.turn_id, "visibility": "private",
                    })],
            }, as_node="orchestrator")
            return AgentResponse(session_id=request.session_id, turn_id=request.turn_id,
                                 status="staff_owned", reply=None,
                                 identity_status=state["identity"]["status"],
                                 stop_reason="staff_owned", tool_calls=[], error=None)
        turn_results = state.get("turn_results", {})
        previous = turn_results.get(request.turn_id)
        if admission == "replay":
            response = AgentResponse.model_validate(previous["response"])
            if response.reply is not None:
                response = response.model_copy(update={
                    "reply": render_output(trust.vault, response.reply),
                })
            return response
        masked = None if no_input else mask_input(trust.vault, request.message,
                                                      spoken=request.spoken())
        turn = {
            **state,
            "turn_id": request.turn_id,
            "channel": request.channel,
            "call_date": request.call_date,
            "messages": [] if no_input else [HumanMessage(
                content=masked,
                id=f"human:{request.turn_id}", additional_kwargs={
                    "turn_id": request.turn_id,
                    "visibility": "private" if state["identity"]["status"] == "resolved"
                    else "conversation",
                    # What the rules read: teencode expanded (chat), product names and
                    # numbers written out (hotline). The model still reads the words above.
                    "canonical": prepare_text(
                        masked, source="audio" if request.spoken() else "chat",
                        vault=trust.vault, call_date=request.call_date)[1],
                })],
            "tool_calls": [],
            "final_response": None,
            "callback_observed": trust.open_callbacks is not None,
            "orchestration": initial_orchestration(),
            "version": state["version"] + 1,
        }
        if opening:
            # Nothing was said, so nothing is perceived; the nodes that read the turn's perception
            # (identity, the brief's ranking) get an empty one rather than a missing key.
            turn["perception"] = {"intent": "opening", "entities": [], "uncertainties": []}
        if not no_input and os.getenv("API_INPUT_GUARD_DEBUG", "").strip() == "1":
            tokens = re.findall(r"\[\[[A-Z]+_[0-9]+\]\]", turn["messages"][0].content)
            logger.info("Input Guard: message_admitted=true, pii_tokens=%s", tokens)
        improvement = self._improvement_for_session(request.session_id)
        context = LLMContext(client=self.context.client, model=self.context.model,
                             crm_client=self.context.crm_client,
                             rag_client=self.context.rag_client,
                             memory=self.context.memory,
                             policy_search=self.context.policy_search,
                             require_checkout_readback=self.context.require_checkout_readback,
                             improvement_service=improvement,
                             improvement_release_id=improvement.release_id if improvement else None,
                             trust=trust,
                             deadline=asyncio.get_running_loop().time() + self.turn_timeout,
                             staff_copilot=staff_copilot,
                             owner_guard=lambda: self._owner_updates.get(
                                 request.session_id, (owner, owner_epoch)) == (expected_owner, owner_epoch)
                             and (not staff_copilot or staff_guard()),
                             final_continuation=continuation,
                             output_mode=getattr(request, "output_mode", "text"),
                             opening_call=opening,
                             approved_quote_snapshot=(
                                 state.get("quote_snapshot") if continuation else None),
                             turn_request=(None if opening else trust.session_request))
        # Bound before the try: the failure path below reaches the same update, and a
        # failed turn has nothing to remember.
        remember_later: tuple[dict, asyncio.Task | None] | None = None
        # The rules read the turn before the graph; the model's reading runs beside it and
        # only feeds the memory write after the reply is out.
        extraction: asyncio.Task | None = None
        streamed_sentences: list[str] = []
        try:
            # One budget covers perception, identity lookup, planning and tool calls.
            async with asyncio.timeout(self.turn_timeout):
                if execution_allowed(turn, context) and not no_input:
                    remaining_time(context)
                    history = add_messages(state["messages"], turn["messages"])
                    if _needs_llm_perception(masked):
                        extraction = asyncio.create_task(run_pipeline(
                            history, request.turn_id, request.call_date,
                            channel=request.channel, spoken=request.spoken(), vault=trust.vault,
                            client=context.client, model=self._extract_model(context),
                            mode="llm"))
                        # Read so a failure is never reported as "exception never retrieved".
                        extraction.add_done_callback(
                            lambda task: None if task.cancelled() else task.exception())
                    perception = await run_pipeline(
                        history, request.turn_id, request.call_date,
                        channel=request.channel, spoken=request.spoken(), vault=trust.vault,
                        client=context.client, model=context.model, mode="rules",
                    )
                    turn.update(check_result({
                        "perception": perception.model_dump(mode="json"),
                        "orchestration": {
                            **turn["orchestration"],
                            "step_count": turn["orchestration"]["step_count"] + 1,
                            "next_action": None,
                        },
                    }, context))
                if copilot:
                    result = await self.copilot_graph.ainvoke(turn, config=config, context=context)
                elif emit is None:
                    result = await self.graph.ainvoke(turn, config=config, context=context)
                else:
                    result = None
                    brief_signalled = False
                    async for mode, chunk in self.graph.astream(
                            turn, config=config, context=context,
                            stream_mode=["custom", "values"]):
                        if mode == "custom":
                            event = dict(chunk)
                            if event.get("type") == "sentence":
                                event["text"] = render_output(trust.vault, event["text"])
                                if isinstance(event["text"], str) and event["text"].strip():
                                    streamed_sentences.append(event["text"].strip())
                            await emit(event)
                        else:
                            result = chunk
                            if opening and not brief_signalled:
                                nxt = (chunk.get("orchestration") or {}).get("next_action")
                                if nxt and nxt not in ("identity", "retrieval"):
                                    brief_signalled = True
                                    await emit({"type": "brief_ready"})
                                    if brief_ack is not None:
                                        try:
                                            await asyncio.wait_for(brief_ack.wait(), timeout=0.5)
                                        except TimeoutError:
                                            pass
                                    else:
                                        await asyncio.sleep(0)
            if copilot:
                paused = await self.copilot_graph.aget_state(config)
                if paused.next:
                    # The draft waits at ``confirm``; perception's reading waits with it.
                    self._copilot_extraction[request.session_id] = extraction
                    trust.session_request = context.turn_request
                    raise CopilotPaused(_interrupt_actions(paused))
            latest = (await self.graph.aget_state(config)).values
            live_owner, live_epoch = self._owner_updates.get(request.session_id, (latest["owner"], 0))
            effective_owner, branch_valid = owner_decision(
                live_owner, owner_epoch, latest["owner"], live_epoch, latest["version"], turn["version"])
            if staff_copilot:
                branch_valid = context.owner_guard() and latest["version"] == turn["version"]
            if not staff_copilot and live_epoch == owner_epoch and latest["owner"] != "agent":
                self._owner_updates[request.session_id] = (effective_owner, live_epoch)
            if not branch_valid:
                if extraction is not None:
                    extraction.cancel()
                ai_message = result["messages"][-1]
                takeover_update = {"owner": effective_owner,
                                   "version": max(latest["version"], turn["version"]) + 1,
                                   "final_response": None}
                if ai_message.type == "ai" and ai_message.id:
                    takeover_update["messages"] = [RemoveMessage(id=ai_message.id)]
                await self.graph.aupdate_state(config, takeover_update, as_node="orchestrator")
                return AgentResponse(session_id=request.session_id, turn_id=request.turn_id,
                                     status="staff_owned", reply=None,
                                     identity_status=latest["identity"]["status"],
                                     stop_reason="staff_owned", tool_calls=[], error=None)
            reply = validate_output(result["final_response"])
            reply = render_output(trust.vault, reply)
            if emit is not None:
                timeline.record("reply_ready", began=time.perf_counter())
                await emit({"type": "reply_ready", "reply": reply})
            # Remembering happens after the reply, in the background: waiting for the parallel
            # extractor and writing memory change nothing the customer is told this turn, so
            # the reply does not wait for them. Scheduled at the end of this method, after the
            # turn's own checkpoint update, so the two never interleave.
            # An opening only recalls existing facts and carries no new customer information.
            if result["messages"][-1].additional_kwargs.get("privacy_response"):
                if extraction is not None:
                    extraction.cancel()
            elif not opening:
                remember_later = (result, extraction)
            self._link_channels(request.session_id, trust)
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="completed", reply=reply,
                identity_status=result["identity"]["status"],
                stop_reason=result["orchestration"]["stop_reason"],
                tool_calls=result["tool_calls"], error=None,
            )
        except Exception as exc:
            remember_later = None
            if extraction is not None:
                extraction.cancel()
            logger.error("Agent turn failed: %s; frames=%s", type(exc).__name__,
                         [(frame.name, frame.lineno)
                          for frame in traceback.extract_tb(exc.__traceback__)])
            raw_latest = (await self.graph.aget_state(config)).values or {}
            latest = {
                **state,
                **turn,
                **{k: v for k, v in raw_latest.items()
                   if v not in ("", None, [], {}) or k in ("handoff_brief", "handoff_ticket_id", "handoff_turn_id")},
            }
            if not raw_latest.get("handoff_status"):
                latest["handoff_status"] = state.get("handoff_status", "none")
                latest["handoff_brief"] = state.get("handoff_brief")
                latest["handoff_ticket_id"] = state.get("handoff_ticket_id")
                latest["handoff_turn_id"] = state.get("handoff_turn_id")
            latest["owner"] = raw_latest.get("owner") or state["owner"]
            latest["version"] = (raw_latest["version"]
                                 if raw_latest.get("version", 0) > turn["version"]
                                 else turn["version"])
            latest["session_id"] = request.session_id
            latest["turn_id"] = request.turn_id
            latest["channel"] = request.channel
            latest["call_date"] = request.call_date
            live_owner, live_epoch = self._owner_updates.get(
                request.session_id, (latest.get("owner", state["owner"]), 0))
            effective_owner, branch_valid = owner_decision(
                live_owner, owner_epoch, latest.get("owner", state["owner"]),
                live_epoch, latest.get("version", turn["version"]), turn["version"])
            if staff_copilot:
                branch_valid = context.owner_guard()
            recovered = _recovered_turn_reply(streamed_sentences, context.executed_calls) if branch_valid else None
            if recovered:
                from langchain_core.messages import AIMessage

                internal_reply = trust.vault.redact(recovered)
                ai_msg = AIMessage(
                    content=internal_reply,
                    additional_kwargs={
                        "turn_id": request.turn_id,
                        "streamed": bool(streamed_sentences),
                        "visibility": ("private" if latest.get("identity", {}).get("status") == "resolved"
                                       else "conversation"),
                    },
                )
                merged_messages = add_messages(state["messages"], [*turn["messages"], ai_msg])
                stop_reason = "deadline" if isinstance(exc, TimeoutError) else "final"
                recovered_state = {
                    **latest,
                    "messages": Overwrite(merged_messages),
                    "tool_calls": context.executed_calls,
                    "final_response": internal_reply,
                    "orchestration": {**initial_orchestration(), "stop_reason": stop_reason},
                }
                await self.graph.aupdate_state(config, recovered_state, as_node="orchestrator")
                if emit is not None:
                    timeline.record("reply_ready", began=time.perf_counter())
                    await emit({"type": "reply_ready", "reply": recovered})
                result = {**latest, "messages": merged_messages, "final_response": internal_reply,
                          "tool_calls": context.executed_calls}
                remember_later = (result, None)
                self._link_channels(request.session_id, trust)
                response = AgentResponse(
                    session_id=request.session_id, turn_id=request.turn_id,
                    status="completed", reply=recovered,
                    identity_status=latest.get("identity", state["identity"])["status"],
                    stop_reason=stop_reason,
                    tool_calls=context.executed_calls, error=None,
                )
            else:
                # Never restore a previous customer's context after a lookup boundary.
                if trust.identity and (trust.identity.identity_changed or (
                    state["identity"]["customer_ref"]
                    and state["identity"]["customer_ref"] != trust.identity.customer_ref
                )):
                    update = invalidate_private_context(state, request.turn_id)
                    removals = update.pop("messages")
                    state = {**state, **update, "messages": add_messages(state["messages"], removals)}
                    turn_results = {}
                if request.session_id in self._owner_updates:
                    state = {**state, "owner": self._owner_updates[request.session_id][0]}
                # Restore the current checkpoint head, including pre-turn handoff state so a
                # failed turn never leaves a partial/orphan handoff ticket in state.
                await self.graph.aupdate_state(
                    config, {**state, "messages": Overwrite(state["messages"]),
                             "tool_calls": context.executed_calls,
                             "final_response": None,
                             "handoff_status": state.get("handoff_status", "none"),
                             "handoff_brief": state.get("handoff_brief"),
                             "handoff_ticket_id": state.get("handoff_ticket_id"),
                             "handoff_turn_id": state.get("handoff_turn_id"),
                             # Cùng lý do: một lượt lỗi không được để lại lịch hẹn mồ côi
                             # mà khách chưa bao giờ nghe xác nhận.
                             "callback_notices": state.get("callback_notices"),
                             "orchestration": {
                                 **initial_orchestration(), "stop_reason": "error",
                             }}, as_node="orchestrator",
                )
                # The type and the frames, never the message or the traceback: a
                # provider puts the request in its error text, so that string can carry
                # the customer's number and the API key straight into the log file.
                logger.error("turn %s failed: %s; frames=%s", request.turn_id,
                             type(exc).__name__,
                             [(frame.name, frame.lineno)
                              for frame in traceback.extract_tb(exc.__traceback__)])
                response = AgentResponse(
                    session_id=request.session_id, turn_id=request.turn_id,
                    status="failed", reply=None,
                    identity_status=state["identity"]["status"], stop_reason="error",
                    tool_calls=context.executed_calls,
                    error=Error(
                        code="turn_timeout" if isinstance(exc, TimeoutError) else "execution_error",
                        message=("Hệ thống phản hồi quá thời gian cho phép. Vui lòng thử lại."
                                 if isinstance(exc, TimeoutError) else "Không thể hoàn thành lượt xử lý."),
                        source="harness",
                    ),
                )
        self.context.used_exemplar_ids[:] = context.used_exemplar_ids
        if response.status == "completed" and not opening and not result["messages"][-1].additional_kwargs.get("privacy_response"):
            trust.session_request = context.turn_request
        else:
            trust.session_request = None
        internal_response = response.model_dump(mode="json")
        if response.status == "completed":
            # Replay state is model-adjacent. Never checkpoint the restored customer view.
            internal_response["reply"] = result["final_response"]
        await self.graph.aupdate_state(
            config,
            {"turn_results": {
                **turn_results,
                request.turn_id: {"fingerprint": fingerprint, "response": internal_response},
            }},
            as_node="orchestrator",
        )
        if copilot and remember_later is not None:
            # Memory reads what the customer heard: written when the staff member sends.
            self._copilot_deferred[request.session_id] = remember_later
            remember_later = None
        if remember_later is not None:
            self._memory_tasks[request.session_id] = asyncio.create_task(
                self._remember_in_background(request.session_id, *remember_later))
        return response

    # ------------------------------------------------------------------ C.6 copilot

    async def copilot_suggest(self, request: AgentRequest, *, staff_guard=None, history=()) -> dict:
        """Draft the reply to a customer turn without sending it.

        Every step of an automatic turn runs (perception, identity, retrieval, read tools,
        guards) on the copilot graph. Returns ``{"kind": "reply", "text", "response"}`` or,
        when the agent wants a write tool, ``{"kind": "action", "actions"}``; the action then
        waits in the checkpoint for :meth:`copilot_resume`. Nothing is remembered yet.
        """
        request, fingerprint = prepare_request(request)
        lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
        async with lock:
            try:
                response = await self._run_turn(request, fingerprint, copilot=True,
                                                staff_guard=staff_guard, copilot_history=history)
            except CopilotPaused as paused:
                return {"kind": "action", "actions": paused.actions}
            if response.status == "completed":
                await self._mark_draft(request.session_id)
            return {"kind": "reply", "text": response.reply, "response": response}

    async def _record_staff_history(self, session_id: str, history, *, initial=None) -> None:
        from langchain_core.messages import AIMessage

        config = {"configurable": {"thread_id": session_id}}
        state = (await self.graph.aget_state(config)).values
        existing = {message.id for message in state.get("messages", [])}
        trust = self._trust.setdefault(session_id, SessionTrust())
        messages = []
        for row in history:
            role = row["sender_type"]
            if role not in ("customer", "staff", "agent"):
                continue
            key = (f"human:{row.get('runtime_turn_id', row['client_message_id'])}" if role == "customer"
                   else f"chat:{row['id']}")
            if key in existing:
                continue
            cls = HumanMessage if role == "customer" else AIMessage
            messages.append(cls(id=key, content=mask_input(trust.vault, row["content"]),
                                additional_kwargs={"author": role, "visibility": "private"}))
        if messages:
            await self.graph.aupdate_state(config, {**(initial if not state and initial else {}),
                                                   "messages": messages}, as_node="orchestrator")

    async def record_staff_reply(self, session_id: str, row: dict, *, draft_turn_id: str | None) -> None:
        async with self._session_locks.setdefault(session_id, asyncio.Lock()):
            snapshot = await self.copilot_graph.aget_state({"configurable": {"thread_id": session_id}})
            state = snapshot.values
            if not state or _interrupt_actions(snapshot):
                return  # The next draft imports the persisted transcript.
            last = state["messages"][-1] if state.get("messages") else None
            used_draft = bool(draft_turn_id and state.get("turn_id") == draft_turn_id)
            if used_draft and last and last.additional_kwargs.get("copilot") == "pending":
                await self.graph.aupdate_state(
                    {"configurable": {"thread_id": session_id}},
                    {"messages": [RemoveMessage(id=last.id)]}, as_node="orchestrator")
            await self._record_staff_history(session_id, [row])
            if used_draft:
                deferred = self._copilot_deferred.pop(session_id, None)
                if deferred is not None:
                    state = await self.session_state(session_id)
                    self._memory_tasks[session_id] = asyncio.create_task(
                        self._remember_in_background(
                            session_id, {**state, "final_response": state["messages"][-1].content},
                            deferred[1]))

    async def _mark_draft(self, session_id: str) -> None:
        """Tag the turn's reply as a pending draft and keep it out of ``final_response``.

        With ``final_response`` empty, the chat coordinator does not settle this turn (a
        callback notice or a transfer is applied when the reply is sent, not before).
        """
        from langchain_core.messages import AIMessage

        config = {"configurable": {"thread_id": session_id}}
        state = (await self.graph.aget_state(config)).values
        last = state["messages"][-1] if state.get("messages") else None
        if last is None or last.type != "ai":
            return
        await self.graph.aupdate_state(config, {
            "messages": [AIMessage(id=last.id, content=last.content, additional_kwargs={
                **last.additional_kwargs, "copilot": "pending"})],
            "final_response": None,
        }, as_node="orchestrator")

    def _improvement_for_session(self, session_id: str):
        service = self.context.improvement_service
        if service is None or not self._follow_improvement_releases:
            return service
        if session_id not in self._session_improvement:
            from ecommerce_callcenter_agent.improvement.service import ImprovementService

            if service.store.active_release_id() != service.release_id:
                service = ImprovementService(service.store)
                self.context.improvement_service = service
                self.context.improvement_release_id = service.release_id
            self._session_improvement[session_id] = service
        return self._session_improvement[session_id]

    async def copilot_pending_actions(self, session_id: str) -> list[dict]:
        snapshot = await self.copilot_graph.aget_state({"configurable": {"thread_id": session_id}})
        return _interrupt_actions(snapshot) if snapshot.next else []

    async def copilot_resume(self, session_id: str, decision: dict, *, staff_guard=None) -> dict:
        """Continue a draft held at ``confirm`` with the staff member's decision.

        ``decision`` is ``{"approve": bool, "reason": str | None, "edits": {...}}``. Approved
        calls run (with the edits applied); a refusal is returned to the model as a tool
        result, and the agent drafts another answer. Same return shape as ``copilot_suggest``.
        """
        from langgraph.types import Command
        from ecommerce_callcenter_agent.agent import timeline

        lock = self._session_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            config = {"configurable": {"thread_id": session_id}, "recursion_limit": 64}
            snapshot = await self.copilot_graph.aget_state(config)
            if not snapshot.next:
                raise ValueError("copilot_nothing_pending")
            state = snapshot.values
            trust = self._trust.setdefault(session_id, SessionTrust())
            owner, owner_epoch = self._owner_updates.get(session_id, (state["owner"], 0))
            staff_copilot = staff_guard is not None and owner == "staff"
            expected_owner = "staff" if staff_copilot else "agent"
            improvement = self._improvement_for_session(session_id)
            context = LLMContext(client=self.context.client, model=self.context.model,
                                 crm_client=self.context.crm_client,
                                 rag_client=self.context.rag_client,
                                 memory=self.context.memory,
                                 policy_search=self.context.policy_search,
                                 require_checkout_readback=self.context.require_checkout_readback,
                                 improvement_service=improvement,
                                 improvement_release_id=improvement.release_id if improvement else None,
                                 trust=trust,
                                 deadline=asyncio.get_running_loop().time() + self.turn_timeout,
                                 staff_copilot=staff_copilot,
                                 owner_guard=lambda: self._owner_updates.get(
                                     session_id, (owner, owner_epoch)) == (expected_owner, owner_epoch)
                                 and (not staff_copilot or staff_guard()),
                                 output_mode="text",
                                 turn_request=trust.session_request)
            self._timelines[session_id] = timeline.start()
            async with asyncio.timeout(self.turn_timeout):
                result = await self.copilot_graph.ainvoke(
                    Command(resume=decision), config=config, context=context)
            after = await self.copilot_graph.aget_state(config)
            if after.next:
                return {"kind": "action", "actions": _interrupt_actions(after)}
            reply = render_output(trust.vault, validate_output(result["final_response"]))
            self._copilot_deferred[session_id] = (
                result, self._copilot_extraction.pop(session_id, None))
            trust.session_request = context.turn_request
            await self._mark_draft(session_id)
            return {"kind": "reply", "text": reply,
                    "tool_calls": result.get("tool_calls") or []}

    async def copilot_send(self, session_id: str, text: str, *, edited: bool) -> dict:
        """The staff member sent ``text``: it replaces the draft and memory reads it.

        The draft keeps its message id, so the tool results of the turn stay in history
        beside the sentence the customer actually received.
        """
        from langchain_core.messages import AIMessage

        lock = self._session_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            config = {"configurable": {"thread_id": session_id}}
            state = (await self.graph.aget_state(config)).values
            last = state["messages"][-1] if state.get("messages") else None
            if last is None or last.type != "ai" or last.additional_kwargs.get("copilot") != "pending":
                raise ValueError("copilot_nothing_pending")
            trust = self._trust.setdefault(session_id, SessionTrust())
            masked = mask_input(trust.vault, text)
            delivery_metadata = dict(last.additional_kwargs)
            if edited:
                delivery_metadata.pop("checkout_readback", None)
            await self.graph.aupdate_state(config, {
                "messages": [AIMessage(id=last.id, content=masked, additional_kwargs={
                    **delivery_metadata, "copilot": "sent",
                    # Words a person wrote are never a source for a later figure.
                    "author": "staff" if edited else "agent"})],
                "final_response": masked,
            }, as_node="orchestrator")
            deferred = self._copilot_deferred.pop(session_id, None)
            if deferred is not None:
                result = (await self.graph.aget_state(config)).values
                self._memory_tasks[session_id] = asyncio.create_task(
                    self._remember_in_background(session_id, result, deferred[1]))
            return {"text": render_output(trust.vault, masked)}

    async def copilot_discard(self, session_id: str) -> None:
        """Drop a draft or a pending action (the call ended, or the mode went back to auto)."""
        from langchain_core.messages import AIMessage

        lock = self._session_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            config = {"configurable": {"thread_id": session_id}}
            snapshot = await self.copilot_graph.aget_state(config)
            state = snapshot.values or {}
            last = state["messages"][-1] if state.get("messages") else None
            extraction = self._copilot_extraction.pop(session_id, None)
            deferred = self._copilot_deferred.pop(session_id, None)
            for task in (extraction, deferred[1] if deferred else None):
                if task is not None:
                    task.cancel()
            if snapshot.next and isinstance(last, AIMessage) and last.tool_calls:
                await self.copilot_graph.aupdate_state(config, {
                    "messages": [RemoveMessage(id=last.id)], "final_response": None,
                    "orchestration": initial_orchestration(),
                }, as_node="respond")
            elif isinstance(last, AIMessage) and last.additional_kwargs.get("copilot") == "pending":
                await self.graph.aupdate_state(config, {
                    "messages": [RemoveMessage(id=last.id)], "final_response": None,
                }, as_node="orchestrator")

    def _link_channels(self, session_id: str, trust: SessionTrust) -> None:
        """Remember which chat account a resolved phone was confirmed on."""
        if self.context.memory is None or trust.identity is None \
                or trust.identity.identity_status != "resolved":
            return
        phone = trust.identifiers.get("phone")
        if not phone:
            return
        for kind, value in self._session_channels.get(session_id, {}).items():
            self._channel_links[(kind, value)] = (phone, trust.identity.customer_ref)

    def bind_vault(self, session_id: str, vault):
        """Give a session a durable vault before its first turn, if it has none yet.

        The host owns persistence; the runtime only needs its tokens to keep meaning
        something afterwards. An in-memory vault already in use is left alone, so a
        caller without a store (the eval runner, a unit test) is unaffected.
        """
        trust = self._trust.setdefault(session_id, SessionTrust())
        if vault is not None and getattr(vault, "backed", lambda: False)()                 and not trust.vault.backed():
            trust.vault = vault
        return trust.vault

    def bind_callback_reader(self, session_id: str, reader, *, clock=None):
        trust = self._trust.setdefault(session_id, SessionTrust())
        trust.open_callbacks = reader
        trust.callback_clock = clock

    def forget_session(self, session_id: str) -> None:
        """Drop every trace of a session from this process (used by customer erasure)."""
        self._trust.pop(session_id, None)
        self._session_improvement.pop(session_id, None)
        self._session_channels.pop(session_id, None)
        self._owner_updates.pop(session_id, None)

    def display_vault(self, session_id: str):
        """A detached copy of this session's vault, for rendering what a person sees.

        ``None`` when this process holds no session for that conversation (it restarted,
        or the conversation belongs to another worker): the caller then renders every
        token as hidden rather than resolving it against someone else's mapping.
        """
        trust = self._trust.get(session_id)
        return trust.vault.copy() if trust is not None else None

    def redact_for_trace(self, session_id: str, text: str) -> str:
        """Project text to a human-readable BTC trace without restoring PII."""
        return self._trust[session_id].vault.render_audit(text)

    def redact_value_for_trace(self, session_id: str, value):
        """Project a JSON-shaped diagnostic value without exposing vault tokens or PII."""
        return self._trust[session_id].vault.render_audit_data(value)

    def system_value_for_trace(self, session_id: str, value):
        """A JSON-shaped record of what the system did: real phone and address, ID and bank masked.

        For the exported tool calls and memory writes. The organisers want the values the tool
        actually ran with there (they are not scored as a leak); the customer-facing text and
        the operational logs keep :meth:`redact_value_for_trace`.
        """
        return self._trust[session_id].vault.render_system_data(value)

    def _extract_model(self, context: LLMContext) -> str:
        """The model alias for the parallel extractor: cheaper than the answer's if configured."""
        return os.environ.get("SUDO_EXTRACT_MODEL", "").strip() or context.model

    def turn_timeline(self, session_id: str) -> list[dict]:
        """The timed steps of this session's latest turn (model calls, tool calls)."""
        from ecommerce_callcenter_agent.agent import timeline

        return timeline.events(self._timelines.get(session_id))

    async def flush_memory(self, session_id: str | None = None) -> None:
        """Wait for memory writes still running in the background.

        One session, or every session when ``session_id`` is None. Anything that reads what
        memory holds for a session -- its next turn, ``session_state`` (and so a session
        close), an erasure -- calls this first. A write that failed was already logged.
        """
        sessions = [session_id] if session_id is not None else list(self._memory_tasks)
        for sid in sessions:
            task = self._memory_tasks.pop(sid, None)
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)

    async def _remember_in_background(self, session_id: str, result: dict,
                                      extraction: asyncio.Task | None) -> None:
        """The memory write of one turn, after its reply has gone out.

        Never raises: a failure is logged and the session goes on, exactly as a failed
        write did when it ran inline.
        """
        try:
            patch = await self._remember_async(result, extraction)
            if patch:
                await self.graph.aupdate_state(
                    {"configurable": {"thread_id": session_id}}, patch, as_node="orchestrator")
        except Exception as exc:  # noqa: BLE001 - a background write must not crash the loop
            logger.error("background memory write failed: %s", type(exc).__name__)
            if extraction is not None:
                extraction.cancel()

    async def _remember_async(self, result: dict, extraction: asyncio.Task | None) -> dict:
        """Wait for the parallel extractor, merge it in, then write memory.

        Runs in the background after the reply, so the wait costs the customer nothing and
        can be longer than a reply could afford. An extractor that is still late or failed
        is left out and the rules' reading is written alone.
        """
        from ecommerce_callcenter_agent.agent.advice import focus_from, read_advice
        from ecommerce_callcenter_agent.agent.turn_kind import current_customer_message

        # Which product the reply advised, read beside the wait for the customer's reading.
        advice = asyncio.create_task(read_advice(
            self.context.client, self._extract_model(self.context),
            customer_text=current_customer_message(result),
            reply=result.get("final_response") or "", turn_id=result.get("turn_id") or ""))
        working: dict = {}
        if extraction is not None:
            from ecommerce_callcenter_agent.agent.contracts import PerceptionResult
            from ecommerce_callcenter_agent.agent.memory import merge_extraction
            from ecommerce_callcenter_agent.agent.working import slots_with_extraction

            wait = float(os.environ.get("SUDO_EXTRACT_WAIT_S", "8"))
            try:
                llm_perception = await asyncio.wait_for(asyncio.shield(extraction), timeout=wait)
            except Exception:     # a timeout and a model failure are handled the same way
                llm_perception = None
                capture_trace.record("extraction", turn_id=result.get("turn_id"),
                                     status="timeout_or_error")
            if llm_perception is not None:
                merged = merge_extraction(
                    PerceptionResult.model_validate(result["perception"]), llm_perception)
                result = {**result, "perception": merged.model_dump(mode="json")}
                # The model's reading feeds the rest of the call, not only long-term memory.
                working = slots_with_extraction(result, result["perception"]["entities"])
        focus = focus_from(await advice, result.get("product_focus"))
        focused = {"product_focus": focus} if focus != result.get("product_focus") else {}
        # Memory reads the focus too: product_advised is the product advised, not inferred.
        result = {**result, **focused}
        return {**self._remember(result), **working, **focused}

    def _remember(self, result: dict) -> dict:
        """Persist the turn's facts and events, returning a state patch.

        Separated from the turn's own error handling so that the two cannot be confused: this
        never raises, and a failure here leaves the response untouched.
        """
        if self.context.memory is None or not callable(
                getattr(self.context.memory, "write_engine", None)):
            return {}
        from ecommerce_callcenter_agent.agent.memory import remember_turn

        # The address the customer gave is a vault token in the graph; memory keeps it as
        # said, so it is handed the vault's restorer for this call only, never in state.
        trust = self._trust.get(result.get("session_id"))
        if trust is not None:
            result = {**result, "_restore_private": trust.vault.restore}
        return remember_turn(result, self.context.memory)

    def close_session(self, state: dict, **kwargs) -> None:
        """Close a session's episode, which no request/response turn can know to do.

        A hotline call ends when the line drops and a chat after thirty idle minutes; neither
        signal reaches this API. Inferring an end from the last turn would close a session the
        customer is still thinking about, so the host calls this.
        """
        session_id = state.get("session_id")
        live_service = self._session_improvement.pop(session_id, None)
        if live_service is not None and session_id and state.get("turn_results"):
            task = asyncio.create_task(self._learn_from_closed_session(
                live_service.store.path, session_id, tuple(state["turn_results"].values())))
            self._improvement_tasks.add(task)
            task.add_done_callback(self._improvement_tasks.discard)
        if self.context.memory is None:
            return
        from ecommerce_callcenter_agent.agent.memory import close_session

        close_session(state, self.context.memory, **kwargs)

    async def _learn_from_closed_session(self, path, session_id, turns):
        from ecommerce_callcenter_agent.improvement.runtime_signals import collect_session_policy_gaps

        try:
            await asyncio.to_thread(collect_session_policy_gaps, path, session_id, turns)
        except Exception as exc:
            logger.warning("Could not record closed session signals: %s", type(exc).__name__)

    async def flush_improvement(self) -> None:
        await asyncio.gather(*tuple(self._improvement_tasks), return_exceptions=True)

    async def erase_customer(self, customer_ref: str, reason: str):
        """Act on a verified erasure request.

        Verification is the caller's: this method does not decide whether the person asking
        is the person whose memory it is. It clears the store's rows, drops the PII vaults of
        that customer's sessions and resets their graph checkpoints, then returns a report
        naming what no process here can reach.

        Not reachable from a conversation. The business rule is a confirmed request, and
        wiring it to anything a model can trigger would make an erasure something a prompt
        could cause.
        """
        if self.context.memory is None:
            return None
        # A write still running could put back what is about to be erased.
        await self.flush_memory()
        from ecommerce_callcenter_agent.agent.memory import erase_customer

        result = erase_customer({}, self.context.memory, customer_ref=customer_ref,
                                reason=reason, trust_by_session=self._trust)
        # A chat-account link is personal data of the same customer.
        self._channel_links = {key: link for key, link in self._channel_links.items()
                               if link[1] != customer_ref}
        for session in result.sessions:
            await self._forget_session(session)
        return result

    async def _forget_session(self, session_id: str) -> None:
        """Drop the working context of one session, keeping nothing private behind.

        Reuses the same invalidation an identity boundary uses, so an erasure and a speaker
        change clear exactly the same things; a second mechanism would drift from the first.
        """
        config = {"configurable": {"thread_id": session_id}}
        snapshot = await self.graph.aget_state(config)
        if not snapshot.values:
            return
        state = snapshot.values
        update = invalidate_private_context(state, state["turn_id"])
        update["turn_results"] = {}
        await self.graph.aupdate_state(config, update, as_node="orchestrator")

    async def session_state(self, session_id: str) -> dict:
        """The current checkpoint for a session, for the host to pass to close_session.

        Waits for that session's background memory write first, so a session is never
        closed (or inspected) with its last turn's facts still being written.
        """
        await self.flush_memory(session_id)
        snapshot = await self.graph.aget_state(
            {"configurable": {"thread_id": session_id}})
        return snapshot.values or {}
