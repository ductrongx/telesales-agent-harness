"""Host-only CRM binding for real commerce tools."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes.tool import _same_order_already_resolved
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.guardrails import action
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient

ROOT = Path(__file__).resolve().parents[1]
DATE = "2026-10-15"
#: The turn as one where a transfer is the model's choice: a PB-06/PB-07 reason was given
#: earlier in the call (``handoff_rules.handoff_verdict`` -> ``allowed``).
ALLOWED_TRANSFER = patch("ecommerce_callcenter_agent.agent.turn_kind.handoff_verdict",
                         return_value={"verdict": "allowed", "reasons": ["customer_asked"]})
SKU = "SKU-AP-X"


def tool_call(name, args, call_id="provider-id"):
    return {"role": "assistant", "tool_calls": [{"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}]}


class ScriptedModel:
    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            message = {"role": "assistant", "content": json.dumps({
                "intent": "order_inquiry", "entities": [], "uncertainties": []})}
        else:
            self.requests.append(kwargs)
            step = next(self.steps)
            message = step if isinstance(step, dict) else {"role": "assistant", "content": step}
        return ModelResponse(choices=[{"message": message}])


class CommerceHostBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # These tests are about what the host allows a tool to do, not about how long the first
        # retrieval of a cold process takes, so the soft time budget is out of the way.
        budget = patch.object(action, "TURN_SOFT_BUDGET_S", 1000.0)
        budget.start()
        self.addCleanup(budget.stop)
        self.client = CommerceMCPClient.from_config(ROOT / "configs/mcp.json")
        await self.client.__aenter__()
        self.addAsyncCleanup(self.client.__aexit__, None, None, None)
        rows = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        customer = next(row for row in rows if row["customer_id"] == "C001")
        self.phone = customer["phone"]

    def request(self, turn, message="Tôi muốn đặt hàng, lên đơn giúp tôi rồi kiểm tra đơn hàng."):
        return AgentRequest(session_id="commerce-boundary", turn_id=turn,
                            message=message, channel="hotline",
                            call_date=DATE, identifiers={"phone": self.phone})


    def test_final_guard_blocks_unknown_and_success_after_later_customer_turn(self):
        create = {"id": "create-1", "type": "tool_call", "name": "order_create",
                  "args": {"sku": SKU, "qty": 1, "price_vnd": 100}}
        candidate = {"name": "order_create",
                     "args": {"sku": SKU, "qty": 1, "price_vnd": 100}}
        latest_customer = HumanMessage(content="Đồng ý, lên đơn chuyển khoản.",
                                        additional_kwargs={"turn_id": "later-real-turn"})

        def blocked(payload, customer=latest_customer):
            state = {"messages": [
                AIMessage(content="", tool_calls=[create]),
                ToolMessage(content=json.dumps(payload), tool_call_id="create-1"),
                customer,
            ]}
            return _same_order_already_resolved(state, candidate)

        self.assertTrue(blocked({
            "ok": True, "data": {"order_id": "ORD-1"},
        }))
        self.assertTrue(blocked({
            "ok": False, "data": None,
            "error": {"kind": "timeout", "code": "tool_timeout"},
        }))
        expanded = {"name": "order_create", "args": {"lines": [{"sku": SKU, "qty": 2}]}}
        self.assertTrue(_same_order_already_resolved({"messages": [
            AIMessage(content="", tool_calls=[create]),
            ToolMessage(content=json.dumps({"ok": False, "error": {"kind": "timeout"}}),
                        tool_call_id="create-1"),
            latest_customer,
        ]}, expanded))
        self.assertFalse(blocked({
            "ok": False, "data": {"error": "cod_limit_exceeded"},
            "error": {"kind": "business", "code": "cod_limit_exceeded"},
        }))
        self.assertFalse(blocked(
            {"ok": True, "data": {"order_id": "ORD-1"}},
            HumanMessage(content="Mua thêm một đơn nữa giúp tôi.",
                         additional_kwargs={"turn_id": "new-order-turn"}),
        ))
    async def test_shifted_callback_is_not_booked_without_consent(self):
        requested = "2026-10-18T07:30"
        model = ScriptedModel(
            tool_call("schedule_callback", {"callback_at": requested}),
            "Giờ đó shop chưa mở. Chị đồng ý để em hẹn 8 giờ ngày 19/10 không ạ?",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        response = await runtime.run(self.request(
            "callback", "Em gọi lại lúc 7 giờ 30 sáng ngày 18/10 nhé."))
        self.assertEqual(response.status, "completed", response.error)
        self.assertFalse(any(call["name"] == "schedule.callback" for call in response.tool_calls))
        state = await runtime.session_state("commerce-boundary")
        self.assertIn("callback_time_requires_confirmation",
                      {item["reason_code"] for item in state["rejected_calls"]})
        model.steps = iter([
            tool_call("schedule_callback", {"callback_at": "2026-10-19T08:00"}, "confirmed-id"),
            "Dạ, em đã hẹn gọi lại lúc 8 giờ sáng ngày 19/10 ạ.",
        ])
        confirmed = await runtime.run(self.request(
            "confirm-callback", "Chị đồng ý, em gọi lại lúc 8 giờ sáng ngày 19/10 nhé."))
        self.assertEqual(confirmed.status, "completed", confirmed.error)
        booked = [call for call in confirmed.tool_calls if call["name"] == "schedule.callback"]
        state = await runtime.session_state("commerce-boundary")
        self.assertEqual([call["result"]["callback_at"] for call in booked], ["2026-10-19T08:00"],
                         [item["reason_code"] for item in state["rejected_calls"]])

    async def test_privacy_request_never_becomes_a_model_promise_or_business_write(self):
        model = ScriptedModel()
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        first = await runtime.run(self.request("erase-request", "Em xóa giúp chị thông tin cá nhân nhé."))
        self.assertEqual(first.status, "completed", first.error)
        self.assertIn("xác nhận", first.reply)
        confirmed = await runtime.run(self.request("erase-confirm", "Dạ, xóa hết giúp chị."))
        self.assertEqual(confirmed.status, "completed", confirmed.error)
        self.assertIn("chưa thể xác minh", confirmed.reply)
        self.assertEqual(model.requests, [])
        self.assertEqual(confirmed.tool_calls, [])

    async def test_create_status_update_are_identity_bound_and_use_host_date(self):
        quote = await self.client.call_tool("pricing_get_quote", {"sku": SKU, "on": DATE})
        self.assertTrue(quote.ok)
        price = quote.data["final_price_vnd"]
        address = "99 Host Boundary Test Street"
        trust = SessionTrust()
        trust.vault.token(self.phone, "PHONE")
        address_token = trust.vault.token(address, "ADDRESS")
        model = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "on": "2099-01-01",
                                       "price_vnd": price, "address": address_token}),
            "Đơn hàng đã được tạo.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        runtime._trust["commerce-boundary"] = trust
        created = await runtime.run(self.request("create"))
        self.assertEqual(created.status, "completed", created.error)
        create_trace = next(t for t in created.tool_calls if t["name"] == "order.create")
        self.assertEqual(create_trace["args"]["on"], DATE)
        self.assertEqual(create_trace["args"]["address"], address_token)
        self.assertNotIn(address, json.dumps(create_trace, ensure_ascii=False))
        self.assertNotIn(address, json.dumps(created.tool_calls, ensure_ascii=False))
        self.assertNotIn(self.phone, json.dumps(created.tool_calls, ensure_ascii=False))
        order_id = create_trace["result"]["order_id"]
        stored = await self.client.call_tool("order.status", {"order_id": order_id})
        self.assertEqual(stored.data["orders"][0]["address"], address)
        self.assertEqual(stored.data["orders"][0]["customer_phone"], self.phone)

        model.steps = iter((
            tool_call("order_status", {"order_id": order_id}),
            tool_call("order_update", {"order_id": order_id, "action": "return",
                                        "reason": "changed mind", "on": "2099-01-01"}),
            "Đã kiểm tra trạng thái và ghi nhận yêu cầu trả hàng.",
        ))
        checked = await runtime.run(self.request("status-update"))
        self.assertEqual(checked.status, "completed")
        status = next(t for t in checked.tool_calls if t["name"] == "order.status")
        update = next(t for t in checked.tool_calls if t["name"] == "order.update")
        self.assertEqual(status["args"], {"order_id": order_id})
        self.assertEqual(update["args"]["on"], DATE)
        self.assertEqual(status["result"]["orders"][0]["order_id"], order_id)

    async def test_unrelated_order_and_model_phone_are_denied(self):
        model = ScriptedModel(tool_call("order_status", {"order_id": "order-not-owned"}))
        model.steps = iter((
            {**tool_call("order_status", {"order_id": "order-not-owned"}),
             "tool_calls": tool_call("order_status", {"order_id": "order-not-owned"})["tool_calls"]
             + tool_call("order_status", {"order_id": "another-order",
                                          "customer_phone": self.phone}, "provider-id-2")["tool_calls"]},
            "Không thể xác minh các đơn hàng này.",
        ))
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        response = await runtime.run(self.request("denied"))
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.tool_calls, [])
        history = model.requests[-1]["messages"]
        failures = [json.loads(message["content"]) for message in history
                    if message["role"] == "tool"]
        codes = [failure["error"]["code"] for failure in failures]
        self.assertEqual(codes, ["order_not_owned", "trusted_argument_requires_context"])
        self.assertNotIn(self.phone, json.dumps(history, ensure_ascii=False))

    async def test_ambiguous_crm_identity_cannot_create_order(self):
        rows = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(
            encoding="utf-8"))["customers"]
        by_phone = {}
        for row in rows:
            if row.get("phone"):
                by_phone.setdefault(row["phone"], []).append(row["customer_id"])
        shared_phone = next(phone for phone, refs in by_phone.items() if len(refs) > 1)
        model = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "price_vnd": 1}),
            "Cần xác minh khách hàng trước khi đặt hàng.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        request = self.request("ambiguous").model_copy(
            update={"identifiers": {"phone": shared_phone}})
        response = await runtime.run(request)
        self.assertEqual(response.tool_calls, [])
        history = model.requests[-1]["messages"]
        failure = next(json.loads(message["content"]) for message in history
                       if message["role"] == "tool")
        self.assertEqual(failure["error"]["code"], "trusted_identity_required")
        self.assertNotIn(shared_phone, json.dumps(history, ensure_ascii=False))

    async def test_rejected_price_has_no_success_result_or_order_commit(self):
        model = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "price_vnd": 1}),
            "Giá chưa khớp, chưa tạo được đơn.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        response = await runtime.run(self.request(
            "bad-price", "Tôi muốn đặt hàng, lên đơn giúp tôi, giao về 12 Lê Duẩn, Quận 1, TP.HCM."))
        self.assertEqual(response.status, "completed", response.error)
        trace = next(t for t in response.tool_calls if t["name"] == "order.create")
        self.assertIn("result", trace)
        self.assertEqual(trace["result"]["error"], "price_mismatch")
        self.assertEqual(runtime._trust["commerce-boundary"].created_orders, {})

    async def test_unknown_address_token_never_reaches_order_backend(self):
        """A token the vault never issued is dropped. With no address on file the order still
        goes in (BTC's order.create takes address as optional) and the model is told to ask for
        the address after it."""
        model = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "price_vnd": 4890000,
                                       "address": "[[ADDRESS_999]]"}),
            "Dạ em đã lên đơn, chị cho em xin địa chỉ giao hàng ạ.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        response = await runtime.run(self.request(
            "unknown-address", "Lên đơn giúp tôi, giao về địa chỉ cũ nhé."))
        self.assertEqual(response.status, "completed", response.error)
        self.assertNotIn("ADDRESS_999", json.dumps(response.tool_calls))
        created = [t for t in response.tool_calls if t["name"] == "order.create"]
        self.assertTrue(created and created[0].get("result", {}).get("order_id"), created)
        self.assertFalse(created[0]["args"].get("address"))
        outcome = next(json.loads(m["content"]) for m in model.requests[-1]["messages"]
                       if m["role"] == "tool")
        self.assertIn("address_pending", outcome["data"])

    async def test_old_address_is_used_when_an_earlier_order_has_one(self):
        """"Địa chỉ cũ" names the address of the customer's earlier order: no question."""
        first_call = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "price_vnd": 4890000}),
            "Dạ em đã lên đơn ạ.",
        )
        first = await AgentRuntime(first_call, crm_client=self.client, turn_timeout=30).run(
            self.request("first-order",
                         "Lên đơn giúp tôi, giao về 12 Lê Duẩn, Quận 1, TP.HCM nhé."))
        self.assertTrue(any(t["name"] == "order.create" and t.get("result", {}).get("order_id")
                            for t in first.tool_calls), first.tool_calls)
        model = ScriptedModel(
            tool_call("order_create", {"sku": SKU, "price_vnd": 4890000}),
            "Dạ em đã lên đơn, giao về địa chỉ đơn trước ạ.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        # A later call: a new session, so the CRM record is read again with that order.
        response = await runtime.run(self.request(
            "old-address", "Lên đơn giúp tôi, giao về địa chỉ cũ nhé.").model_copy(
                update={"session_id": "commerce-boundary-later"}))
        self.assertEqual(response.status, "completed", response.error)
        self.assertTrue(any(t["name"] == "order.create" and t.get("result", {}).get("order_id")
                            for t in response.tool_calls), response.tool_calls)

    async def test_handoff_tool_queues_ticket_and_only_host_can_transfer_session_owner(self):
        brief = {
            "escalation_reason": "khach_yeu_cau_gap_nguoi",
            "conversation_summary": "Khách yêu cầu nhân viên hỗ trợ thêm, chưa chọn sản phẩm.",
            "product_advised": None, "price_quoted_vnd": None,
            "open_questions": ["Khách cần tư vấn trực tiếp với nhân viên."],
            "next_action": "Nhân viên tiếp nhận và làm rõ nhu cầu.",
            "generated_at": DATE + "T10:00:00+07:00",
        }
        model = ScriptedModel(
            tool_call("handoff_transfer", {"brief": brief}),
            "Đã gửi yêu cầu hỗ trợ, đang chờ nhân viên tiếp nhận.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        # A transfer the model may choose (``allowed``: a PB-06/PB-07 reason given earlier in
        # the call), so the brief it writes is the one that goes out. A request in this very
        # turn is ``required`` and the host writes the transfer itself.
        request = self.request("handoff").model_copy(
            update={"message": "Chị muốn khiếu nại vì đơn giao trễ quá, mong shop xem xét giúp."})
        with ALLOWED_TRANSFER:
            response = await runtime.run(request)
        self.assertEqual(response.status, "completed", response.error)
        transfer = next(t for t in response.tool_calls if t["name"] == "handoff.transfer")
        self.assertEqual(transfer["result"]["status"], "queued")
        self.assertTrue(transfer["result"]["brief_ok"])
        self.assertNotIn(self.phone, json.dumps(transfer, ensure_ascii=False))
        self.assertEqual(transfer["args"]["brief"]["escalation_reason"],
                         "khach_yeu_cau_gap_nguoi")
        config = {"configurable": {"thread_id": request.session_id}}
        state = (await runtime.graph.aget_state(config)).values
        self.assertEqual(state["owner"], "agent", "queued is not a staff acceptance")
        # What the chat host reads to open the staff case: the ticket and the brief as sent.
        self.assertEqual(state["handoff_status"], "queued")
        self.assertEqual(state["handoff_ticket_id"], transfer["result"]["ticket_id"])
        self.assertEqual(state["handoff_turn_id"], request.turn_id)
        self.assertEqual(state["handoff_brief"]["customer_phone"], self.phone)
        self.assertEqual(state["handoff_brief"]["next_action"], brief["next_action"])
        self.assertEqual(await runtime.run(request), response)
        self.assertEqual(len(model.requests), 2, "replay must not request another ticket")
        await runtime.set_owner(request.session_id, "staff")
        staff_turn = await runtime.run(request.model_copy(update={"turn_id": "after-accept"}))
        self.assertEqual(staff_turn.status, "staff_owned")
        self.assertIsNone(staff_turn.reply)
        self.assertEqual(len(model.requests), 2)

    async def test_incomplete_handoff_brief_is_returned_to_the_model_not_ticketed(self):
        """The host names the missing fields; no ticket is queued for a person."""
        model = ScriptedModel(
            tool_call("handoff_transfer", {"brief": {"escalation_reason": "khac"}}),
            "Chưa gửi được yêu cầu bàn giao do thiếu thông tin.",
            # The customer asked for a person, so the host asks once more for the transfer.
            "Chưa gửi được yêu cầu bàn giao do thiếu thông tin.",
        )
        runtime = AgentRuntime(model, crm_client=self.client, turn_timeout=30)
        # A transfer left to the model (``allowed``), so only the brief it wrote is what the
        # host returns.
        with ALLOWED_TRANSFER:
            response = await runtime.run(self.request(
                "incomplete-handoff", "Tôi muốn khiếu nại vì đơn giao trễ quá, không ai báo gì."))
        self.assertEqual(response.status, "completed", response.error)
        self.assertFalse(any(t["name"] == "handoff.transfer" for t in response.tool_calls))
        outcome = next(json.loads(m["content"]) for m in model.requests[-1]["messages"]
                       if m["role"] == "tool")
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["error"]["code"], "handoff_brief_incomplete")
        for field in ("conversation_summary", "open_questions", "next_action"):
            self.assertIn(field, outcome["error"]["message"])
