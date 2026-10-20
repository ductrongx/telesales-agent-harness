"""Run the chat graph using LangGraph checkpoints keyed by session ID."""
import asyncio
import hashlib
import json

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Overwrite

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, AgentResponse, Error
from ecommerce_callcenter_agent.agent.harness import build_graph
from ecommerce_callcenter_agent.agent.nodes.plan import LLMContext
from ecommerce_callcenter_agent.agent.state import AgentState
from ecommerce_callcenter_agent.llm.client import LLMClient


class AgentRuntime:
    def __init__(self, client: LLMClient, model: str = "fast") -> None:
        self.checkpointer = InMemorySaver()
        self.graph = build_graph(self.checkpointer)
        self.context = LLMContext(client=client, model=model)
        self._session_locks: dict[str, asyncio.Lock] = {}

    async def run(self, request: AgentRequest) -> AgentResponse:
        request = AgentRequest.model_validate(request).model_copy(deep=True)
        payload = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        lock = self._session_locks.setdefault(request.session_id, asyncio.Lock())
        async with lock:
            return await self._run_turn(request, fingerprint)

    async def _run_turn(self, request: AgentRequest, fingerprint: str) -> AgentResponse:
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
        turn_results = state.get("turn_results", {})
        previous = turn_results.get(request.turn_id)
        if previous is not None:
            if previous["fingerprint"] == fingerprint:
                return AgentResponse.model_validate(previous["response"])
            return AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="failed", reply=None,
                identity_status=state["identity_status"], stop_reason="error", tool_calls=[],
                error=Error(code="turn_conflict", message="Turn ID đã được dùng với nội dung khác.", source="harness"),
            )
        turn = {
            **state,
            "turn_id": request.turn_id,
            "channel": request.channel,
            "call_date": request.call_date,
            "messages": [HumanMessage(content=request.message)],
            "tool_calls": [],
            "version": state["version"] + 1,
        }
        try:
            result = await self.graph.ainvoke(turn, config=config, context=self.context)
            reply = result["messages"][-1].content
            if not isinstance(reply, str):
                raise TypeError("Node plan phải trả về phản hồi text.")
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="completed", reply=reply,
                identity_status=result["identity_status"], stop_reason="final",
                tool_calls=result["tool_calls"], error=None,
            )
        except Exception:
            # Restore the current checkpoint head, not a second session store.
            await self.graph.aupdate_state(
                config, {**state, "messages": Overwrite(state["messages"])}, as_node="plan",
            )
            response = AgentResponse(
                session_id=request.session_id, turn_id=request.turn_id,
                status="failed", reply=None,
                identity_status=state["identity_status"], stop_reason="error", tool_calls=[],
                error=Error(code="execution_error", message="Không thể hoàn thành lượt xử lý.", source="harness"),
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
