"""Run the chat graph using LangGraph checkpoints keyed by session ID."""
import asyncio
import hashlib
import json
import math
import re

from langchain_core.messages import HumanMessage, RemoveMessage
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Overwrite

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, AgentResponse, Error
from ecommerce_callcenter_agent.agent.harness import build_graph
from ecommerce_callcenter_agent.agent.context import LLMContext, SessionTrust
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.identity.context import invalidate_private_context
from ecommerce_callcenter_agent.identity.evidence import IdentityEvidence
from ecommerce_callcenter_agent.llm.client import LLMClient


class AgentRuntime:
    def __init__(self, client: LLMClient, model: str = "fast", *, crm_client=None,
                 turn_timeout: float = 8.0) -> None:
        self.checkpointer = InMemorySaver()
        self.graph = build_graph(self.checkpointer)
        self.context = LLMContext(client=client, model=model, crm_client=crm_client)
        self._session_locks: dict[str, asyncio.Lock] = {}
        self._trust: dict[str, SessionTrust] = {}
        self._owner_updates: dict[str, tuple[str, int]] = {}
        if not math.isfinite(turn_timeout) or turn_timeout <= 0:
            raise ValueError("turn_timeout must be positive and finite")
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
        config = {"configurable": {"thread_id": session_id}}
        state = (await self.graph.aget_state(config)).values
        if state:
            await self.graph.aupdate_state(config, {"owner": owner,
                "version": state["version"] + 1}, as_node="plan")

    async def run(self, request: AgentRequest, *,
                  trusted_evidence: tuple[IdentityEvidence, ...] | None = None) -> AgentResponse:
        request = AgentRequest.model_validate(request).model_copy(deep=True)
        payload = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
        async with lock:
            return await self._run_turn(request, fingerprint, trusted_evidence)

    async def _run_turn(self, request: AgentRequest, fingerprint: str,
                        trusted_evidence: tuple[IdentityEvidence, ...] | None) -> AgentResponse:
        config = {"configurable": {"thread_id": request.session_id}}
        snapshot = await self.graph.aget_state(config)
        if snapshot.values:
            state = snapshot.values
        else:
            state = AgentState(
                session_id=request.session_id, turn_id=request.turn_id, channel=request.channel,
                call_date=request.call_date, customer_ref=None,
                identity_status="unverified", owner="agent", version=0, stage="S1",
                messages=[], conversation_summary="", memory_context={"query": "", "items": []},
                confirmed_slots={}, pending_items=[], cart=[], quote_snapshot=None,
                handoff_requested=False, tool_calls=[],
                turn_results={},
            )
        existing = state.get("turn_results", {}).get(request.turn_id)
        if existing is not None and existing["fingerprint"] != fingerprint:
            return AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="failed", reply=None, identity_status=state["identity_status"],
                stop_reason="error", tool_calls=[],
                error=Error(code="turn_conflict", message="Turn ID đã được dùng với nội dung khác.",
                            source="harness"),
            )
        trust = self._trust.setdefault(request.session_id, SessionTrust())
        owner, owner_epoch = self._owner_updates.get(request.session_id, (state["owner"], 0))
        if state["owner"] != owner:
            state = {**state, "owner": owner}
        supplied = dict(request.identifiers)
        identifiers_changed = bool(trust.identifiers and supplied and any(
            trust.identifiers.get(k) != v for k, v in supplied.items()))
        speaker_changed = bool(re.search(
            r"(?i)(?:tôi|mình|em|anh|chị)\s+(?:là người khác|không phải người (?:vừa|lúc nãy))"
            r"|(?:đổi|chuyển)\s+người\s+(?:nói|liên hệ)|người khác\s+(?:đang|dùng|nói)",
            request.message,
        ))
        evidence = trust.evidence if trusted_evidence is None else trusted_evidence
        if any(not isinstance(e, IdentityEvidence) or e.session_id != request.session_id
               for e in evidence):
            raise ValueError("Evidence must be host-issued and bound to this session")
        if speaker_changed or (identifiers_changed and trusted_evidence is None):
            evidence = ()
        evidence = tuple(e for e in evidence if e.valid())
        revoked = bool(state["identity_status"] == "verified" and (
            evidence != trust.evidence or not evidence))
        boundary = speaker_changed or identifiers_changed or revoked
        if supplied:
            trust.identifiers = supplied if identifiers_changed else {**trust.identifiers, **supplied}
        if speaker_changed and not supplied:
            trust.identifiers = {}
        trust.evidence = evidence
        for key, value in trust.identifiers.items():
            trust.vault.token(value, {"phone": "PHONE", "zalo_id": "ZALO", "fb_id": "FB"}[key])
        if boundary:
            trust.lookup_key = None
            if snapshot.values:
                update = invalidate_private_context(state, request.turn_id)
                update["stage"] = "S1"
                await self.graph.aupdate_state(config, update, as_node="plan")
                state = (await self.graph.aget_state(config)).values
        if state["owner"] != "agent":
            # Check before replay too: an old AI reply must not be replayed after takeover.
            await self.graph.aupdate_state(config, {
                "turn_id": request.turn_id, "channel": request.channel, "call_date": request.call_date,
                "messages": [HumanMessage(content=trust.vault.redact(request.message),
                    id=f"human:{request.turn_id}", additional_kwargs={
                        "turn_id": request.turn_id, "visibility": "private",
                    })],
            }, as_node="plan")
            return AgentResponse(session_id=request.session_id, turn_id=request.turn_id,
                                 status="staff_owned", reply=None,
                                 identity_status=state["identity_status"],
                                 stop_reason="staff_owned", tool_calls=[], error=None)
        turn_results = state.get("turn_results", {})
        previous = turn_results.get(request.turn_id)
        if previous is not None:
            if previous["fingerprint"] != fingerprint:
                return AgentResponse(
                    session_id=request.session_id, turn_id=request.turn_id,
                    status="failed", reply=None, identity_status=state["identity_status"],
                    stop_reason="error", tool_calls=[],
                    error=Error(code="turn_conflict", message="Turn ID đã được dùng với nội dung khác.",
                                source="harness"),
                )
            return AgentResponse.model_validate(previous["response"])
        turn = {
            **state,
            "turn_id": request.turn_id,
            "channel": request.channel,
            "call_date": request.call_date,
            "messages": [HumanMessage(content=trust.vault.redact(request.message),
                                      id=f"human:{request.turn_id}", additional_kwargs={
                                          "turn_id": request.turn_id,
                                          "visibility": "private" if state["identity_status"] == "verified"
                                          else "conversation",
                                      })],
            "tool_calls": [],
            "version": state["version"] + 1,
        }
        try:
            context = LLMContext(client=self.context.client, model=self.context.model,
                                 crm_client=self.context.crm_client, trust=trust,
                                 owner_guard=lambda: self._owner_updates.get(
                                     request.session_id, (owner, owner_epoch)) == ("agent", owner_epoch))
            async with asyncio.timeout(self.turn_timeout):
                result = await self.graph.ainvoke(turn, config=config, context=context)
            latest = (await self.graph.aget_state(config)).values
            live_owner, live_epoch = self._owner_updates.get(request.session_id, (latest["owner"], 0))
            if live_owner != "agent" or live_epoch != owner_epoch or latest["version"] != turn["version"]:
                ai_message = result["messages"][-1]
                takeover_update = {"owner": live_owner,
                                   "version": max(latest["version"], turn["version"]) + 1}
                if ai_message.type == "ai" and ai_message.id:
                    takeover_update["messages"] = [RemoveMessage(id=ai_message.id)]
                await self.graph.aupdate_state(config, takeover_update, as_node="plan")
                return AgentResponse(session_id=request.session_id, turn_id=request.turn_id,
                                     status="staff_owned", reply=None,
                                     identity_status=latest["identity_status"],
                                     stop_reason="staff_owned", tool_calls=[], error=None)
            reply = result["messages"][-1].content
            if not isinstance(reply, str):
                raise TypeError("Node plan phải trả về phản hồi text.")
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="completed", reply=reply,
                identity_status=result["identity_status"], stop_reason="final",
                tool_calls=result["tool_calls"], error=None,
            )
        except Exception as exc:
            # Never restore an old private scope after identity was revoked mid-turn.
            if trust.identity and (trust.identity.identity_changed or (
                state["customer_ref"] and state["customer_ref"] != trust.identity.customer_ref
            )):
                update = invalidate_private_context(state, request.turn_id)
                removals = update.pop("messages")
                state = {**state, **update, "messages": add_messages(state["messages"], removals)}
                turn_results = {}
            if request.session_id in self._owner_updates:
                state = {**state, "owner": self._owner_updates[request.session_id][0]}
            # Restore the current checkpoint head, not a second session store.
            await self.graph.aupdate_state(
                config, {**state, "messages": Overwrite(state["messages"])}, as_node="plan",
            )
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="failed", reply=None,
                identity_status=state["identity_status"], stop_reason="error", tool_calls=[],
                error=Error(
                    code="turn_timeout" if isinstance(exc, TimeoutError) else "execution_error",
                    message=("Hệ thống phản hồi quá thời gian cho phép. Vui lòng thử lại."
                             if isinstance(exc, TimeoutError) else "Không thể hoàn thành lượt xử lý."),
                    source="harness",
                ),
            )
        await self.graph.aupdate_state(
            config,
            {"turn_results": {
                **turn_results,
                request.turn_id: {"fingerprint": fingerprint, "response": response.model_dump(mode="json")},
            }},
            as_node="plan",
        )
        return response
