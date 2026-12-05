"""Regression tests for live browser QA fixes (2026-11-25):
- Split-brain prevention on streaming / handoff timeout
- Jina v3 local snapshot check & RAG startup warmup
- A stale recommendation or a previous refusal does not replace product choice
- Delivery address extraction (unaccented, with trailing phone, vault token, remembered)
- Callback phrasing detection + guaranteed callback_at confirmation + COD > 10M proactive warning
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
import json

from ecommerce_callcenter_agent.agent.advisor import suggestion
from ecommerce_callcenter_agent.agent.checkout import (
    _chosen_despite_unmet_need,
    assemble_order_create,
    checkout_projection,
    checkout_view,
    order_refusal,
    stated_delivery_address,
)
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes.orchestrator import _host_callback
from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply
from ecommerce_callcenter_agent.agent.request import turn_contract
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime, _recovered_turn_reply
from ecommerce_callcenter_agent.agent.state import initial_identity, initial_orchestration, initial_retrieval_context
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.perception.fallback import fallback_entities
from ecommerce_callcenter_agent.perception.intent import read as read_intent
from ecommerce_callcenter_agent.rag.model_encoders import _cached_revision_present


class LiveQaSyncFixesTests(unittest.TestCase):
    def test_fallback_extracts_has_children_unaccented_and_advisor_picks_child_lock_model(self):
        entities = fallback_entities(
            "shop oi tu van giup minh may loc khong khi cho phong ngu 25m2 nha co em be nho, ngan sach tam 5tr",
            "t1", "2026-10-15",
        )
        by_name = {e.name: e.value for e in entities}
        self.assertEqual(by_name.get("room_area_m2"), 25)
        self.assertIs(by_name.get("has_children"), True)

        # Negation is ignored.
        neg = fallback_entities("nha khong co tre nho, phong 25m2", "t2", "2026-10-15")
        self.assertNotIn("has_children", {e.name for e in neg})

        # Advisor ranks AirPure Y (child_safe_lock=True, 5.2M <= 5M * 1.10) above Xiaomi 4 Lite.
        state = {
            "turn_id": "t1",
            "messages": [
                AIMessage(content="", tool_calls=[{"id": "c1", "name": "catalog_search", "args": {}}]),
                ToolMessage(tool_call_id="c1", content=json.dumps({"ok": True, "data": {"items": [
                    {"sku": "SKU-XM-4L", "name": "Máy lọc không khí Xiaomi Smart 4 Lite",
                     "list_price_vnd": 2990000, "attributes": {"room_area_m2": 43, "child_safe_lock": False}},
                    {"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y",
                     "list_price_vnd": 5200000, "attributes": {"room_area_m2": 30, "child_safe_lock": True}},
                ]}})),
            ],
            "perception": {"entities": [e.model_dump(mode="json") for e in entities]},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "call_brief": {},
        }
        advice = suggestion(state)
        self.assertEqual((advice or {}).get("best", {}).get("sku"), "SKU-AP-Y")

    def test_product_misses_stated_need_requires_a_choice_even_after_prior_advice(self):
        state_advised = {
            "session_id": "s2", "turn_id": "t2", "call_date": "2026-10-17",
            "messages": [
                HumanMessage(content="alo shop oi, hom truoc chi hoi may loc khong khi ne",
                             additional_kwargs={"turn_id": "t1"}),
                AIMessage(content="Dạ hôm trước mình xem Xiaomi Smart 4 Lite 2.990.000đ, chị muốn em lên đơn luôn nhé?",
                          additional_kwargs={"turn_id": "t1"}),
                HumanMessage(content="ong xa chi ok roi, chot cho chi 1 may nha",
                             additional_kwargs={"turn_id": "t2"}),
            ],
            "perception": {"entities": []},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "call_brief": {
                "profile_facts": {
                    "has_children": True,
                    "room_area_m2": 25,
                    "product_advised": {"value": "SKU-XM-4L"},
                },
                "products_advised": [{"sku": "SKU-XM-4L", "price_quoted_vnd": 2990000}],
            },
        }
        self.assertFalse(_chosen_despite_unmet_need(state_advised, "SKU-XM-4L"))
        self.assertEqual(order_refusal(state_advised, {"sku": "SKU-XM-4L"}), "product_misses_stated_need")

        # A generic go-ahead after a two-model question still leaves the model unresolved.
        state_warned_once = {
            "session_id": "s2", "turn_id": "t3", "call_date": "2026-10-17",
            "messages": [
                HumanMessage(content="chot cho chi 1 may nha", additional_kwargs={"turn_id": "t2"}),
                AIMessage(content="Dạ máy không có khóa trẻ em, chị lấy mẫu này hay AirPure Y ạ?",
                          additional_kwargs={"turn_id": "t2"}),
                HumanMessage(content="ok em len don luon cho chi nhe", additional_kwargs={"turn_id": "t3"}),
            ],
            "perception": {"entities": []},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "rejected_calls": [{"turn_id": "t2", "tool_name": "order.create",
                                "reason_code": "product_misses_stated_need"}],
            "call_brief": {"profile_facts": {"has_children": True, "room_area_m2": 25}},
        }
        self.assertFalse(_chosen_despite_unmet_need(state_warned_once, "SKU-XM-4L"))
        self.assertEqual(order_refusal(state_warned_once, {"sku": "SKU-XM-4L", "qty": 2}),
                         "product_misses_stated_need")

    def test_delivery_address_unaccented_trailing_phone_vault_and_memory(self):
        # Unaccented "giao ve ... , sdt ..." strips trailing phone cleanly.
        state_unaccented = {
            "turn_id": "t2",
            "messages": [
                HumanMessage(
                    content="ong xa chi ok roi, chot cho chi 1 may nha, giao ve 25 Nguyen Hue Quan 1 TPHCM, sdt [[PHONE_1]]",
                    additional_kwargs={"turn_id": "t2"},
                ),
                AIMessage(content="", tool_calls=[{"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-4L"}}]),
                ToolMessage(tool_call_id="q1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-XM-4L", "final_price_vnd": 2990000, "applied_promos": []}})),
            ],
            "perception": {"entities": []},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "identity": {"status": "resolved", "customer_ref": "C001"},
            "call_brief": {"products_advised": [{"sku": "SKU-XM-4L", "price_quoted_vnd": 2990000}]},
        }
        addr = stated_delivery_address(state_unaccented)
        self.assertEqual(addr, "25 Nguyen Hue Quan 1 TPHCM")
        assembled = assemble_order_create(state_unaccented, {"sku": "SKU-XM-4L", "qty": 1})
        self.assertEqual(assembled.get("address"), "25 Nguyen Hue Quan 1 TPHCM")

        # Masked token after "giao [[ADDR_1]]" (Gap B9).
        state_token = {
            **state_unaccented,
            "messages": [HumanMessage(content="chốt 1 cái giao [[ADDR_1]]", additional_kwargs={"turn_id": "t2"})],
        }
        self.assertEqual(stated_delivery_address(state_token), "[[ADDR_1]]")

        # Remembered address in call_brief.profile_facts.address when none stated this call.
        state_mem = {
            **state_unaccented,
            "messages": [HumanMessage(content="ok chốt đơn cho chị nhé", additional_kwargs={"turn_id": "t2"})],
            "call_brief": {
                "profile_facts": {"address": {"value": "66 Nguyễn Văn Linh, Quận 7", "status": "active"}},
                "products_advised": [{"sku": "SKU-XM-4L", "price_quoted_vnd": 2990000}],
            },
        }
        self.assertEqual(checkout_view(state_mem).get("address"), "66 Nguyễn Văn Linh, Quận 7")

    def test_callback_detection_and_confirmation_and_cod_over_10m_projection(self):
        # Polite callback question & casual "goi cho chi cung duoc" both trigger callback_agreed.
        r1 = read_intent("", "ok de chi ve hoi ong xa xem sao roi mai chi nhan lai nhe, tam 3h chieu mai goi cho chi cung duoc")
        self.assertEqual(r1["callback_agreed"], 1.0)
        r2 = read_intent("", "tam 3h chieu mai goi lai cho chi duoc khong em?")
        self.assertEqual(r2["callback_agreed"], 1.0)

        cb_state = {
            "session_id": "s1", "turn_id": "t3", "call_date": "2026-11-25",
            "identity": {"status": "resolved", "customer_ref": "C001", "identifiers": {}, "matches": [], "reason": None},
            "messages": [
                HumanMessage(
                    content="tam 3h chieu mai goi lai cho chi duoc khong em?",
                    additional_kwargs={"turn_id": "t3", "canonical": "tầm 3h chiều mai gọi lại cho chị được không em?"},
                ),
            ],
            "intents": {"t3": r2},
            "perception": {"entities": []},
            "working_slots": {},
            "orchestration": {"tool_outcomes": [], "tool_rounds": 0, "last_result": None},
            "retrieval_context": initial_retrieval_context(),
            "pending_items": [],
            "call_brief": {},
        }
        ctx = type("Ctx", (), {"final_continuation": False, "crm_client": object(), "output_mode": "text", "opening_call": False})()
        # The classifier recognizes the topic, but a question does not trigger a host write.
        self.assertIsNone(_host_callback(cb_state, ctx))
        confirmed = "Em gọi lại cho chị lúc 15:00 ngày 26/11 nhé."
        cb_state["messages"] = [HumanMessage(content=confirmed, additional_kwargs={"turn_id": "t3"})]
        cb_state["intents"] = {"t3": read_intent("", confirmed)}
        call = _host_callback(cb_state, ctx)
        self.assertIsNotNone(call)
        self.assertEqual(call["args"]["callback_at"], "2026-11-26T15:00")

        # Reply that omits callback time gets explicit confirmation appended.
        booked_state = {
            **cb_state,
            "messages": [
                *cb_state["messages"],
                AIMessage(content="", tool_calls=[{"id": "cb1", "name": "schedule_callback",
                                                   "args": {"callback_at": "2026-11-26T15:00"}}],
                          additional_kwargs={"turn_id": "t3"}),
                ToolMessage(tool_call_id="cb1", content=json.dumps({
                    "ok": True, "data": {"callback_id": "CB1", "callback_at": "2026-11-26T15:00"}})),
            ],
            "tool_calls": [{"name": "schedule.callback", "args": {"callback_at": "2026-11-26T15:00"},
                            "result": {"callback_id": "CB1", "callback_at": "2026-11-26T15:00"}}],
            "verified_claims": [],
        }
        final = finalize_reply("Chị cứ cân nhắc thoải mái, em không giục gì đâu ạ.", booked_state)
        self.assertIn("15:00 ngày 26/11", final)
        self.assertIn("gọi lại", final)

        # COD > 10M proactive flag in checkout_projection and turn_contract.
        cod_state = {
            **cb_state,
            "messages": [
                HumanMessage(content="chốt 2 máy AirPure Pro ship COD nhé", additional_kwargs={"turn_id": "t3"}),
                AIMessage(content="", tool_calls=[{"id": "qo1", "name": "pricing_quote_order", "args": {}}],
                          additional_kwargs={"turn_id": "t3"}),
                ToolMessage(tool_call_id="qo1", content=json.dumps({
                    "ok": True, "data": {"final_total_vnd": 15980000, "units": [
                        {"sku": "SKU-AP-PRO", "final_price_vnd": 7990000},
                        {"sku": "SKU-AP-PRO", "final_price_vnd": 7990000},
                    ]}})),
            ],
            "cart": [{"sku": "SKU-AP-PRO", "qty": 2}],
        }
        proj = checkout_projection(cod_state)
        self.assertIs(proj.get("cod_allowed"), False)
        self.assertEqual(proj.get("total_vnd_today"), 15980000)
        self.assertIn("10.000.000đ", turn_contract(cod_state, ctx))

    def test_cached_revision_present_detects_local_hf_snapshot(self):
        with TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            self.assertFalse(_cached_revision_present(cache_dir, "jinaai/jina-embeddings-v3", "rev123"))
            snap = cache_dir / "models--jinaai--jina-embeddings-v3" / "snapshots" / "rev123"
            snap.mkdir(parents=True)
            (snap / "config.json").write_text("{}", encoding="utf-8")
            self.assertTrue(_cached_revision_present(cache_dir, "jinaai/jina-embeddings-v3", "rev123"))

    def test_recovered_turn_reply_helper(self):
        self.assertEqual(
            _recovered_turn_reply(["Dạ đơn của chị đang giao ạ."], [
                {"name": "handoff.transfer", "result": {"ticket_id": "TK-1"}}
            ]),
            "Dạ đơn của chị đang giao ạ. Dạ em đã gửi yêu cầu chuyển nhân viên phụ trách hỗ trợ tiếp cho mình ạ.",
        )
        self.assertEqual(
            _recovered_turn_reply([], [{"name": "order.create", "result": {"order_id": "OD600001"}}]),
            "Dạ em đã lên đơn OD600001 thành công ạ, bên em sẽ sớm liên hệ xác nhận giao hàng với mình nhé.",
        )
        self.assertIn("chờ thanh toán", _recovered_turn_reply([], [{"name": "order.create", "result": {
            "order_id": "OD600001", "payment_status": "awaiting_payment",
        }}]))
        for status, phrase in (("requested", "đã gửi yêu cầu đổi địa chỉ"),
                               ("request_accepted", "đang chờ xử lý"),
                               ("pickup_scheduled", "đã ghi lịch nhận lại hàng")):
            with self.subTest(status=status):
                reply = _recovered_turn_reply([], [{"name": "order.update", "result": {
                    "order_id": "OD600001", "status": status,
                }}])
                self.assertIn(phrase, reply)
                self.assertNotIn("đã cập nhật đơn", reply)
        self.assertEqual(
            _recovered_turn_reply([], [{"name": "schedule.callback", "result": {"callback_at": "2026-11-26T15:00"}}]),
            "Dạ em đã đặt lịch gọi lại hỗ trợ mình vào 2026-11-26T15:00 ạ.",
        )
        self.assertIsNone(_recovered_turn_reply([], [{"name": "catalog.search", "result": {"items": []}}]))


class LiveQaAsyncFixesTests(unittest.IsolatedAsyncioTestCase):
    async def test_split_brain_recovery_preserves_streamed_and_handoff_reply(self):
        # End-to-end ChatService: if run_stream yields a sentence + handoff state then hits TimeoutError,
        # ChatService completes with 200-equivalent receipt (no split-brain missing agent message).
        with TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp) / "chat.sqlite3")
            store.migrate()

            class StreamThenTimeoutClient:
                async def acompletion(self, **kwargs):
                    raise TimeoutError("simulated late timeout")

            runtime = AgentRuntime(StreamThenTimeoutClient(), turn_timeout=5.0)
            try:
                async def fake_stream(state_input, config=None, context=None, stream_mode=None):
                    yield ("custom", {"type": "sentence", "text": "Dạ đơn máy hút sữa đang giao, em chuyển dược sĩ hỗ trợ chị ạ."})
                    context.executed_calls.append({
                        "name": "handoff.transfer", "args": {}, "result": {"ticket_id": "TK-99"},
                    })
                    await runtime.graph.aupdate_state(config, {
                        "identity": {**initial_identity(), "status": "resolved", "customer_ref": "C032"},
                        "handoff_status": "queued",
                        "handoff_ticket_id": "TK-99",
                        "handoff_turn_id": state_input["turn_id"],
                        "handoff_brief": {
                            "escalation_reason": "cau_hoi_y_te",
                            "conversation_summary": "Khách hỏi thuốc kháng sinh khi cho bé bú.",
                            "open_questions": ["Kháng sinh có ảnh hưởng sữa mẹ không?"],
                            "next_action": "Dược sĩ tư vấn.",
                        },
                    }, as_node="orchestrator")
                    raise TimeoutError("late timeout after stream and handoff")

                chat = ChatService(store, runtime)
                conv = (await chat.create_conversation(
                    channel="zalo_oa", call_date="2026-10-15", identifiers={"phone": "0900000186"}
                ))["conversation"]
                with patch.object(runtime.graph, "astream", side_effect=fake_stream):
                    receipt = await chat.send_message(
                        conv["id"], client_message_id="m1", content="kiểm tra đơn và thuốc kháng sinh",
                    )
                self.assertEqual(receipt["status"], "completed", receipt)
                self.assertIn("dược sĩ", receipt["agent_message"]["content"])
                msgs = await chat.list_messages(conv["id"])
                self.assertEqual([m["sender_type"] for m in msgs], ["customer", "agent"])
                handoffs = await chat.list_handoffs(status="queued")
                self.assertEqual(len(handoffs), 1)
                self.assertEqual(handoffs[0]["external_ticket_id"], "TK-99")
            finally:
                await runtime.flush_memory()
                store.close()


if __name__ == "__main__":
    unittest.main()
