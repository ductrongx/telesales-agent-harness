"""A transfer the agent makes reaches the staff queue; staff accept and talk to the customer."""
from contextlib import asynccontextmanager
import json
from pathlib import Path
import tempfile
import unittest

import httpx
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.handoff_brief import NEXT_ACTION
from ecommerce_callcenter_agent.agent.nodes.tool import _handoff_notice
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.app import create_app
from ecommerce_callcenter_agent.api.services import Services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.tools.mcp_client import (
    CommerceMCPClient, ToolFailure, ToolResult,
)

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-10-15"
BRIEF = {
    "escalation_reason": "khach_yeu_cau_gap_nguoi",
    "conversation_summary": "Khách yêu cầu nhân viên hỗ trợ thêm, chưa chọn sản phẩm.",
    "product_advised": None, "price_quoted_vnd": None,
    "open_questions": ["Khách cần tư vấn trực tiếp với nhân viên."],
    "next_action": "Nhân viên tiếp nhận và làm rõ nhu cầu.",
    "generated_at": DATE + "T10:00:00+07:00",
}


class ScriptedModel:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "other", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = next(self.steps)
            message = step if isinstance(step, dict) else {"role": "assistant", "content": step}
        return ModelResponse(choices=[{"message": message}])


def handoff_call(brief):
    return {"role": "assistant", "tool_calls": [{"id": "handoff-1", "type": "function",
            "function": {"name": "handoff_transfer", "arguments": json.dumps({"brief": brief})}}]}


def result(status="ok", data=None, error=None):
    return ToolResult(business_name="handoff.transfer", mcp_name="handoff_transfer",
                      arguments={}, status=status, duration_ms=1, model_safe=True,
                      data=data, error=error)


class HandoffNoticeTests(unittest.TestCase):
    state = {"turn_id": "turn-7"}

    def test_a_queued_ticket_publishes_the_brief_as_sent(self):
        notice = _handoff_notice(self.state, BRIEF, result(
            data={"ticket_id": "HO-1", "status": "queued", "brief_ok": True}))
        self.assertEqual(notice, {"handoff_status": "queued", "handoff_ticket_id": "HO-1",
                                  "handoff_brief": BRIEF, "handoff_turn_id": "turn-7"})

    def test_an_unanswered_call_is_unknown_for_a_person_to_check(self):
        for kind in ("timeout", "transport"):
            with self.subTest(kind=kind):
                notice = _handoff_notice(self.state, BRIEF, result(
                    "error", error=ToolFailure(kind, "x", "x")))
                self.assertEqual((notice["handoff_status"], notice["handoff_ticket_id"]),
                                 ("unknown", None))

    def test_nothing_transferred_publishes_nothing(self):
        for outcome in (result(data={"error": "brief_invalid", "missing": ["next_action"]}),
                        result("error", error=ToolFailure("validation", "x", "x")),
                        result("error", error=ToolFailure("protocol", "x", "x"))):
            with self.subTest(outcome=outcome):
                self.assertIsNone(_handoff_notice(self.state, BRIEF, outcome))
        self.assertIsNone(_handoff_notice(self.state, None, result(
            data={"ticket_id": "HO-1", "status": "queued"})))


class HandoffFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        crm = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await crm.__aenter__()
        self.addAsyncCleanup(crm.__aexit__, None, None, None)
        store = ChatStore(Path(self.temp.name) / "chat.sqlite3")
        store.migrate()
        self.model = ScriptedModel(
            handoff_call(BRIEF), "Dạ em đã gửi yêu cầu, nhân viên sẽ tiếp nhận ngay ạ.")
        self.chat = ChatService(store, AgentRuntime(self.model, crm_client=crm, turn_timeout=30))

        @asynccontextmanager
        async def services(settings):
            try:
                yield Services(runtime=self.chat.runtime, chat=self.chat)
            finally:
                store.close()

        app = create_app(Settings(), service_factory=services)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        self.addAsyncCleanup(lifespan.__aexit__, None, None, None)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                      base_url="http://test")
        self.addAsyncCleanup(self.http.aclose)

    async def test_valid_phone_sends_schema_valid_brief_to_btc_provider(self):
        from unittest.mock import patch

        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": DATE, "identifiers": {"phone": "0901234567"}})
        cid = created.json()["conversation"]["id"]
        view = {"focus": {"parent_sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"},
                "quote": {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000,
                          "applied_promos": ["COD-0", "GIFT-FILTER"]}}
        from ecommerce_callcenter_agent.agent.checkout import checkout_view as original_checkout

        def checkout(state, *args, **kwargs):
            return {**original_checkout(state, *args, **kwargs), **view}

        with patch("ecommerce_callcenter_agent.agent.checkout.checkout_view", checkout):
            asked = await self.http.post(f"/conversations/{cid}/messages", json={
                "client_message_id": "full-brief",
                "content": "Tôi đợi khá lâu rồi, cho tôi gặp nhân viên để hỏi bảo hành và ưu đãi tặng màng lọc?"})
        self.assertEqual(asked.status_code, 200, asked.text)
        cases = (await self.http.get("/staff/handoffs")).json()["handoffs"]
        case = next(row for row in cases if row["conversation_id"] == cid)
        self.assertEqual(case["provider"], "agent-state")
        self.assertTrue(case["external_ticket_id"].startswith("HO-"))
        brief = self.chat.store.get_handoff(case["id"])["brief_snapshot"]
        self.assertEqual(brief["product_advised"], "SKU-AP-X")
        self.assertEqual(brief["price_quoted_vnd"], 4_890_000)
        self.assertEqual(brief["promo_code"], "GIFT-FILTER")
        self.assertEqual(brief["sentiment"], "kho_chiu")

    async def test_customer_to_queue_to_staff_and_back(self):
        created = await self.http.post("/conversations", json={
            "channel": "web_chat", "call_date": DATE, "identifiers": {}})
        cid = created.json()["conversation"]["id"]
        path = f"/conversations/{cid}/messages"

        asked = await self.http.post(path, json={
            "client_message_id": "c1", "content": "Chị muốn gặp nhân viên để được tư vấn thêm."})
        self.assertEqual(asked.status_code, 200, asked.text)
        self.assertIn("nhân viên", asked.json()["agent_message"]["content"])

        # The transfer opens the case: nobody wrote the state by hand. A customer asking for a
        # person is a required transfer, so the host makes it with a brief it builds itself.
        cases = (await self.http.get("/staff/handoffs")).json()["handoffs"]
        case = next(row for row in cases if row["conversation_id"] == cid)
        self.assertTrue(case["external_ticket_id"].startswith("LOCAL-"))
        self.assertEqual(case["provider"], "workspace")
        self.assertIsNone(case["brief_snapshot"]["customer_phone"])
        self.assertEqual(case["brief_snapshot"]["next_action"],
                         NEXT_ACTION["khach_yeu_cau_gap_nguoi"])
        self.assertEqual(case["brief_snapshot"]["escalation_reason"], "khach_yeu_cau_gap_nguoi")
        self.assertEqual((await self.http.get(f"/conversations/{cid}")).json()["owner_type"], "queue")

        waiting = await self.http.post(path, json={"client_message_id": "c2", "content": "Chị chờ nhé."})
        self.assertEqual(waiting.json()["status"], "queued")
        calls = len(self.model.requests)

        accepted = await self.http.post(f"/staff/handoffs/{case['id']}/accept",
                                        json={"staff_id": "staff-1"})
        self.assertEqual(accepted.json()["status"], "accepted")
        staff = await self.http.post(f"/staff/conversations/{cid}/messages", json={
            "staff_id": "staff-1", "client_message_id": "s1",
            "content": "Chào chị, em là nhân viên tư vấn ạ."})
        self.assertEqual(staff.status_code, 200, staff.text)
        reply = await self.http.post(path, json={"client_message_id": "c3", "content": "Ok em."})
        self.assertEqual(reply.json()["status"], "staff_owned")
        self.assertEqual(len(self.model.requests), calls, "the agent stays quiet once staff own it")

        messages = (await self.http.get(f"{path}")).json()["messages"]
        self.assertEqual([m["sender_type"] for m in messages],
                         ["customer", "agent", "customer", "staff", "customer"])

        closed = await self.http.post(f"/conversations/{cid}/close")
        self.assertEqual(closed.json()["status"], "closed")
        after = (await self.http.get(f"/staff/handoffs/{case['id']}")).json()
        self.assertEqual(after["status"], "closed")


if __name__ == "__main__":
    unittest.main()
