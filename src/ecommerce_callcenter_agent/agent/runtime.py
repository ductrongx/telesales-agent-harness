"""Run the chat graph using LangGraph checkpoints keyed by session ID."""
import asyncio
import logging
import os
import re
import traceback


from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Overwrite

from ecommerce_callcenter_agent.agent.contracts import (
    AgentRequest, AgentResponse, Error, PerceptionResult, TrustedContinuationRequest,
)
from ecommerce_callcenter_agent.agent.harness import build_graph
from ecommerce_callcenter_agent.agent.flags import extract_concurrent
from ecommerce_callcenter_agent.agent.context import LLMContext, SessionTrust
from ecommerce_callcenter_agent.agent.state import (
    AgentState, initial_identity, initial_orchestration, initial_retrieval_context,
)
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.perception.pipeline import run_pipeline


from ecommerce_callcenter_agent.guardrails.input import (
    admit_turn, mask_input, prepare_request, turn_conflicts, validate_turn_timeout,
)
from ecommerce_callcenter_agent.guardrails.output import render_output, owner_decision, validate_output
from ecommerce_callcenter_agent.guardrails.action import execution_allowed, remaining_time
from ecommerce_callcenter_agent.guardrails.result import check_result

logger = logging.getLogger("uvicorn.error")


#: Turn stats kept in memory for whoever measures; older ones are dropped.
STATS_KEPT = 256
#: How long a finished graph waits for the model's extraction, at most; and what it leaves of the
#: turn's budget for the reply to be built. Past that the turn is remembered from the rules alone.
EXTRACT_MERGE_WAIT_S = 6.0
EXTRACT_MERGE_MARGIN_S = 0.5


class _RulesOnlyClient:
    """A client that always fails, so perception returns what its rules found, at once.

    ``extract`` already falls back to its deterministic draft when the model call fails; this
    asks for that draft on purpose, without waiting for a model.
    """

    async def acompletion(self, **kwargs):
        raise RuntimeError("rules-only perception")


class AgentRuntime:
    def __init__(self, client: LLMClient, model: str = "fast", *, crm_client=None,
                 rag_client=None, memory=None, policy_search=None,
                 improvement_service=None,
                 turn_timeout: float = 8.0, stream_ttft: bool = False) -> None:
        self.checkpointer = InMemorySaver()
        self.graph = build_graph(self.checkpointer)
        # memory defaults to None: an agent with no long-term memory is the evaluation's
        # baseline condition, so it must be the default rather than a disabled special case.
        self.context = LLMContext(client=client, model=model, crm_client=crm_client,
                                  rag_client=rag_client, memory=memory,
                                  policy_search=policy_search,
                                  improvement_service=improvement_service,
                                  improvement_release_id=(improvement_service.release_id
                                      if improvement_service is not None else None))
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._trust: dict[str, SessionTrust] = {}
        # Chat accounts linked to the phone a customer confirmed on that chat. Kept only when
        # long-term memory is wired: the memory-less baseline must not remember callers.
        self._channel_links: dict[tuple[str, str], tuple[str, str]] = {}
        self._session_channels: dict[str, dict[str, str]] = {}
        self._owner_updates: dict[str, tuple[str, int]] = {}
        # (session, turn) -> LLMContext.turn_stats, for whoever measures the turn.
        self.last_turn_stats: dict[tuple[str, str], dict] = {}
        # (session, turn) -> perf_counter_ns of the reply's first word; only when streaming.
        self.last_first_text_ns: dict[tuple[str, str], int | None] = {}
        self.stream_ttft = stream_ttft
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

    async def _run_turn(self, request: AgentRequest | TrustedContinuationRequest,
                        fingerprint: str, *, continuation: bool = False) -> AgentResponse:

        self.context.used_exemplar_ids.clear()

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
            "" if continuation else request.message))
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
            if snapshot.values:
                update = invalidate_private_context(state, request.turn_id)
                update["stage"] = "S1"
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
        admission = admit_turn(state, request.turn_id, fingerprint, owner)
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
                "messages": [] if continuation else [HumanMessage(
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
        turn = {
            **state,
            "turn_id": request.turn_id,
            "channel": request.channel,
            "call_date": request.call_date,
            "messages": [] if continuation else [HumanMessage(
                content=mask_input(trust.vault, request.message,
                                   spoken=request.spoken()),
                id=f"human:{request.turn_id}", additional_kwargs={
                    "turn_id": request.turn_id,
                    "visibility": "private" if state["identity"]["status"] == "resolved"
                    else "conversation",
                })],
            "tool_calls": [],
            "final_response": None,
            "orchestration": initial_orchestration(),
            "version": state["version"] + 1,
        }
        if not continuation and os.getenv("API_INPUT_GUARD_DEBUG", "").strip() == "1":
            tokens = re.findall(r"\[\[[A-Z]+_[0-9]+\]\]", turn["messages"][0].content)
            logger.info("Input Guard: message_admitted=true, pii_tokens=%s", tokens)
        context = LLMContext(client=self.context.client, model=self.context.model,
                             crm_client=self.context.crm_client,
                             rag_client=self.context.rag_client,
                             memory=self.context.memory,
                             policy_search=self.context.policy_search,
                             improvement_service=self.context.improvement_service,
                             improvement_release_id=self.context.improvement_release_id,
                             trust=trust,
                             deadline=asyncio.get_running_loop().time() + self.turn_timeout,
                             owner_guard=lambda: self._owner_updates.get(
                                 request.session_id, (owner, owner_epoch)) == ("agent", owner_epoch),
                             final_continuation=continuation,
                             stream_ttft=self.stream_ttft,
                             approved_quote_snapshot=(
                                 state.get("quote_snapshot") if continuation else None))
        # Bound before the try: the failure path below reaches the same update, and a
        # failed turn has nothing to remember.
        memory_patch: dict = {}
        llm_perception: asyncio.Task | None = None
        try:
            # One budget covers perception, identity lookup, planning and tool calls.
            async with asyncio.timeout(self.turn_timeout):
                if execution_allowed(turn, context) and not continuation:
                    remaining_time(context)
                    pipeline_args = (add_messages(state["messages"], turn["messages"]),
                                     request.turn_id, request.call_date)
                    pipeline_kwargs = dict(channel=request.channel, spoken=request.spoken(),
                                           vault=trust.vault, model=context.model)
                    if extract_concurrent():
                        # The model's extraction runs beside the graph. The turn itself uses what
                        # the rules found at once; the model's version is merged in before the
                        # turn is remembered (see _merge_llm_perception).
                        llm_perception = asyncio.create_task(
                            run_pipeline(*pipeline_args, client=context.client, **pipeline_kwargs))
                        perception = await run_pipeline(
                            *pipeline_args, client=_RulesOnlyClient(), **pipeline_kwargs)
                    else:
                        perception = await run_pipeline(
                            *pipeline_args, client=context.client, **pipeline_kwargs)
                    turn.update(check_result({
                        "perception": perception.model_dump(mode="json"),
                        "orchestration": {
                            **turn["orchestration"],
                            "step_count": turn["orchestration"]["step_count"] + 1,
                            "next_action": None,
                        },
                    }, context))
                result = await self.graph.ainvoke(turn, config=config, context=context)
                if llm_perception is not None:
                    result = await self._merge_llm_perception(llm_perception, result, config, context)
            latest = (await self.graph.aget_state(config)).values
            live_owner, live_epoch = self._owner_updates.get(request.session_id, (latest["owner"], 0))
            effective_owner, branch_valid = owner_decision(
                live_owner, owner_epoch, latest["owner"], live_epoch, latest["version"], turn["version"])
            if live_epoch == owner_epoch and latest["owner"] != "agent":
                self._owner_updates[request.session_id] = (effective_owner, live_epoch)
            if not branch_valid:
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
            # Remembering happens after the reply is validated and outside the turn budget.
            # A slow or broken store must not turn a correct answer into a timeout, so the
            # write records its own failure and the next session close retries it.
            memory_patch = self._remember(result)
            self._link_channels(request.session_id, trust)
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="completed", reply=reply,
                identity_status=result["identity"]["status"],
                stop_reason=result["orchestration"]["stop_reason"],
                tool_calls=result["tool_calls"], error=None,
            )
            self.last_turn_stats[(request.session_id, request.turn_id)] = dict(context.turn_stats)
            self.last_first_text_ns[(request.session_id, request.turn_id)] = context.first_text_ns
            while len(self.last_first_text_ns) > STATS_KEPT:
                self.last_first_text_ns.pop(next(iter(self.last_first_text_ns)))
            while len(self.last_turn_stats) > STATS_KEPT:   # a long-running server must not keep every turn
                self.last_turn_stats.pop(next(iter(self.last_turn_stats)))
        except Exception as exc:
            if llm_perception is not None and not llm_perception.done():
                llm_perception.cancel()
            # Locations identify a failed guard/provider path without logging private
            # request data, model text, exception messages or local variable values.
            logger.error("Agent turn failed: %s; frames=%s", type(exc).__name__,
                         [(frame.name, frame.lineno)
                          for frame in traceback.extract_tb(exc.__traceback__)])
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
            # Restore the current checkpoint head, not a second session store.
            await self.graph.aupdate_state(
                config, {**state, "messages": Overwrite(state["messages"]),
                         "tool_calls": context.executed_calls,
                         "final_response": None,
                         "orchestration": {
                             **initial_orchestration(), "stop_reason": "error",
                         }}, as_node="orchestrator",
            )
            # Logged before it becomes a code. "execution_error" was all that reached
            # the trace, so a failed turn could only be guessed at from its latency --
            # and an evaluation that cannot say why a turn failed cannot say whether the
            # failure was the thing it was measuring.
            logger.exception("turn %s failed: %s: %s", request.turn_id,
                             type(exc).__name__, exc)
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
        internal_response = response.model_dump(mode="json")
        if response.status == "completed":
            # Replay state is model-adjacent. Never checkpoint the restored customer view.
            internal_response["reply"] = result["final_response"]
        await self.graph.aupdate_state(
            config,
            {**memory_patch, "turn_results": {
                **turn_results,
                request.turn_id: {"fingerprint": fingerprint, "response": internal_response},
            }},
            as_node="orchestrator",
        )
        return response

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

    def redact_for_trace(self, session_id: str, text: str) -> str:
        """Project text to a human-readable BTC trace without restoring PII."""
        return self._trust[session_id].vault.render_audit(text)

    def redact_value_for_trace(self, session_id: str, value):
        """Project a JSON-shaped diagnostic value without exposing vault tokens or PII."""
        return self._trust[session_id].vault.render_audit_data(value)

    def _remember(self, result: dict) -> dict:
        """Persist the turn's facts and events, returning a state patch.

        Separated from the turn's own error handling so that the two cannot be confused: this
        never raises, and a failure here leaves the response untouched.
        """
        if self.context.memory is None or not callable(
                getattr(self.context.memory, "write_engine", None)):
            return {}
        from ecommerce_callcenter_agent.agent.memory import remember_turn

        return remember_turn(result, self.context.memory)

    async def _merge_llm_perception(self, task, result: dict, config: dict, context) -> dict:
        """Wait for the model's extraction and put it where the rules' version stood.

        The graph ran on the rules' entities. What only the model rules in (a product name, a
        blocker, a quantity) is needed to remember the turn and to keep the working slots of the
        next one, so it is merged in here, before ``_remember``. If the model is late or fails,
        the turn is remembered from the rules' entities alone, which the stats record.
        """
        try:
            loop = asyncio.get_running_loop()
            left = context.deadline - loop.time() - EXTRACT_MERGE_MARGIN_S if context.deadline else None
            wait = EXTRACT_MERGE_WAIT_S if left is None else max(0.1, min(left, EXTRACT_MERGE_WAIT_S))
            full = await asyncio.wait_for(task, timeout=wait)
            merged = check_result({"perception": full.model_dump(mode="json")}, context)["perception"]
        except Exception as error:  # noqa: BLE001 - the turn goes on with what the rules found
            context.turn_stats["extract"] = f"rules_only:{type(error).__name__}"
            return result
        from ecommerce_callcenter_agent.agent.working import observe_slots

        update = {"perception": merged}
        try:
            refreshed = observe_slots({**result, "perception": merged})
            refreshed.pop("turn", None)
            update.update(check_result(refreshed, context))
        except Exception as error:  # noqa: BLE001 - slots stay as the rules left them
            context.turn_stats["extract_slots"] = f"kept:{type(error).__name__}"
        await self.graph.aupdate_state(config, update, as_node="orchestrator")
        # ``extract`` turns a failed model call into the rules' draft instead of raising, and the
        # draft's intent is "unknown"; a real answer always names one.
        degraded = merged.get("intent") in (None, "", "unknown")
        context.turn_stats["extract"] = "merged_degraded" if degraded else "merged"
        return {**result, **update}

    def close_session(self, state: dict, **kwargs) -> None:
        """Close a session's episode, which no request/response turn can know to do.

        A hotline call ends when the line drops and a chat after thirty idle minutes; neither
        signal reaches this API. Inferring an end from the last turn would close a session the
        customer is still thinking about, so the host calls this.
        """
        if self.context.memory is None:
            return
        from ecommerce_callcenter_agent.agent.memory import close_session

        close_session(state, self.context.memory, **kwargs)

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
        """The current checkpoint for a session, for the host to pass to close_session."""
        snapshot = await self.graph.aget_state(
            {"configurable": {"thread_id": session_id}})
        return snapshot.values or {}
