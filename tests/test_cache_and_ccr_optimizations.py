"""Unit tests for KV-cache prefix stability, cost optimizations, and systemic CCR continuity."""
from __future__ import annotations

import asyncio
from datetime import date
import json
import unittest
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.advice import read_advice
from ecommerce_callcenter_agent.agent.brief import compact_call_brief
from ecommerce_callcenter_agent.agent.memory import commerce_ref_candidates
from ecommerce_callcenter_agent.agent.nodes.agent import _complete_reply
from ecommerce_callcenter_agent.agent.nodes.orchestrator import _noop_continuation_reply
from ecommerce_callcenter_agent.agent.request import (
    DATA_UPDATE_HEADER, SKILL_BLOCK_HEADER, application_data, build_request, continue_request,
    conversation_brief, remember_request, resume_plan,
)
from ecommerce_callcenter_agent.agent.runtime import _needs_llm_perception
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.perception.extract import _checked_result, _response_format


def _minimal_state(messages: list, *, turn_id: str = "t1", session_id: str = "s1",
                   identity_status: str = "resolved", customer_ref: str = "C001",
                   call_brief: dict | None = None, call_date: str = "2026-10-20") -> dict:
    return {
        "session_id": session_id,
        "turn_id": turn_id,
        "call_date": call_date,
        "channel": "hotline",
        "messages": messages,
        "identity": {"status": identity_status, "customer_ref": customer_ref,
                     "identifiers": {}, "matches": [], "reason": identity_status},
        "retrieval_context": {"policy": {"items": [], "sources": []}, "status": {}},
        "call_brief": call_brief or {"identity_status": identity_status, "is_returning": False},
        "working_slots": {},
        "pending_items": [],
        "orchestration": {"tool_rounds": 0, "last_result": None, "tool_outcomes": []},
        "tool_calls": [],
        "perception": {"intent": "tu_van", "entities": [], "uncertainties": []},
        "stage": "S2",
        "stage_flags": [],
    }


class CacheAndCostOptimizationTests(unittest.TestCase):
    def test_perception_wire_schema_is_static_across_turn_uuids(self):
        s1 = json.dumps(_response_format(["uuid-1111"]), sort_keys=True)
        s2 = json.dumps(_response_format(["uuid-2222", "uuid-3333"]), sort_keys=True)
        self.assertEqual(s1, s2)
        # Python validation still rejects entities citing an unknown source_turn_id.
        raw = {
            "intent": "hoi_gia",
            "entities": [{"name": "size", "value": "M", "source_turn_id": "foreign-turn",
                          "source_text": "size M", "polarity": "assert"}],
            "uncertainties": [],
        }
        res = _checked_result(raw, {"t1": [("size M", "customer")]}, "t1", "size M",
                              "2026-10-20", recording_context=False, drafts=[])
        self.assertEqual(res.entities, [])

    def test_complete_reply_preserves_tools_and_tool_choice_for_prefix_cache(self):
        captured = {}

        class FakeClient:
            async def acompletion(self, **kwargs):
                captured.update(kwargs)
                return ModelResponse(choices=[{"message": {"role": "assistant", "content": "Dạ bổ sung ạ."}}])

        tools = [{"type": "function", "function": {"name": "pricing_get_quote", "parameters": {}}}]
        ctx = SimpleNamespace(client=FakeClient(), model="fast")
        out = asyncio.run(_complete_reply(
            ctx, [{"role": "user", "content": "Giá và ship?"}],
            {"tools": tools, "tool_choice": "auto", "cache_key": "k"},
            "Giá 4.890.000đ.", [{"text": "phí ship bao nhiêu?", "kind": "shipping"}],
        ))
        self.assertEqual(out, "Dạ bổ sung ạ.")
        self.assertEqual(captured["tools"], tools)
        self.assertEqual(captured["tool_choice"], "auto")

    def test_nested_diff_omits_unchanged_subblocks_and_same_day_inventory_preserves_cache(self):
        from ecommerce_callcenter_agent.agent.request import _diff_data

        old = {
            "retrieval_context": {"policy": {"items": [{"chunk_id": "VC-01", "text": "x" * 200}]},
                                  "status": {"policy_status": "ok"}},
            "stage": {"current": "S3", "flags": [], "checklist": {"a": "long checklist"}},
        }
        new = {
            "retrieval_context": {"policy": {"items": [{"chunk_id": "VC-01", "text": "x" * 200}]},
                                  "status": {"policy_status": "skipped_non_policy"}},
            "stage": {"current": "S3", "flags": ["returning"], "checklist": {"a": "long checklist"}},
        }
        diff = _diff_data(old, new)
        self.assertNotIn("policy", diff["retrieval_context"])
        self.assertNotIn("checklist", diff["stage"])
        self.assertEqual(diff["stage"], {"flags": ["returning"]})

        # Same-day inventory_check aging on Turn 2 must NOT blow away Turn 1's cached prefix.
        ctx = SimpleNamespace(final_continuation=False, improvement_service=None,
                              output_mode="text", opening_call=False, turn_request=None)
        t1_msgs = [
            HumanMessage(content="AirPure X còn hàng không em?", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "inv1", "name": "inventory_check", "args": {"sku": "SKU-AP-X"}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {"sku": "SKU-AP-X", "in_stock": True, "qty": 12}}),
                        name="inventory_check", tool_call_id="inv1", additional_kwargs={"turn_id": "t1"}),
        ]
        s1 = _minimal_state(t1_msgs, turn_id="t1")
        req1 = build_request(s1, ctx)
        remember_request(s1, ctx, req1, cross_turn_ok=True)
        s2 = _minimal_state([
            *t1_msgs,
            AIMessage(content="Dạ AirPure X đang còn hàng ạ.", additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content="Giao về Quận 1 mất mấy ngày em?", additional_kwargs={"turn_id": "t2"}),
        ], turn_id="t2")
        req2 = continue_request(s2, ctx)
        self.assertIsNotNone(req2)
        self.assertEqual(req2[:len(req1)], req1)

    def test_bind_prices_fixes_accessory_price_on_machine_and_deduplicates_promo_fallback(self):
        from ecommerce_callcenter_agent.agent.verifier import bind_prices, bound_reply

        state = _minimal_state([
            HumanMessage(content="Một máy có ưu đãi thay thế nào không em?", additional_kwargs={"turn_id": "t2"}),
            AIMessage(content="", tool_calls=[{"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X"}}],
                      additional_kwargs={"turn_id": "t2"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {
                "sku": "SKU-AP-X", "final_price_vnd": 4890000, "list_price_vnd": 4890000,
                "applied_promos": [{"promo_code": "COD-0", "type": "freecod"}],
            }}), name="pricing_get_quote", tool_call_id="q1", additional_kwargs={"turn_id": "t2"}),
            AIMessage(content="", tool_calls=[{"id": "q2", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-FLT-X"}}],
                      additional_kwargs={"turn_id": "t2"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {
                "sku": "SKU-AP-FLT-X", "final_price_vnd": 690000, "list_price_vnd": 690000, "applied_promos": [],
            }}), name="pricing_get_quote", tool_call_id="q2", additional_kwargs={"turn_id": "t2"}),
        ], turn_id="t2")
        fixed, fixes = bind_prices(
            "Giá máy hôm nay vẫn là 690.000đ, không kèm màng lọc tặng như hôm trước nữa.", state)
        self.assertIn("4.890.000đ", fixed)
        self.assertEqual(fixes, [(690000, 4890000)])
        # Accessory sentence must NOT be overwritten.
        acc_text, acc_fixes = bind_prices("Giá màng lọc hôm nay là 690.000đ ạ.", state)
        self.assertIn("690.000đ", acc_text)
        self.assertEqual(acc_fixes, [])

        # Streamed sentences must not repeat the stock no-alternative promotion line.
        first_sent = bound_reply("Không có ưu đãi khác ạ.", state)
        second_sent = bound_reply("Chị cân nhắc thêm nhé.", state, prior_reply=first_sent)
        self.assertIn("Hiện không có ưu đãi thay thế", first_sent)
        self.assertEqual(second_sent, "")

    def test_cross_turn_continue_request_preserves_exact_prefix_and_emits_delta(self):
        ctx = SimpleNamespace(final_continuation=False, improvement_service=None,
                              output_mode="text", opening_call=False, turn_request=None)
        s1 = _minimal_state([HumanMessage(content="Giá AirPure X bao nhiêu em?",
                                          additional_kwargs={"turn_id": "t1"})], turn_id="t1")
        req1 = build_request(s1, ctx, skill_context="SKILL-A")
        remember_request(s1, ctx, req1, skill_context="SKILL-A", cross_turn_ok=True)

        # Turn 2: same session, same identity, same skill -> exact prefix preserved!
        s2 = _minimal_state([
            HumanMessage(content="Giá AirPure X bao nhiêu em?", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="Dạ AirPure X giá 4.890.000đ ạ.", additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content="Máy còn hàng không em?", additional_kwargs={"turn_id": "t2"}),
        ], turn_id="t2")
        req2 = continue_request(s2, ctx, skill_context="SKILL-A")
        self.assertIsNotNone(req2)
        self.assertEqual(req2[:len(req1)], req1)
        # Same skill is not repeated in the suffix.
        tail_texts = [m["content"] for m in req2[len(req1):] if isinstance(m.get("content"), str)]
        self.assertFalse(any(t.startswith(SKILL_BLOCK_HEADER) for t in tail_texts))
        # Different skill IS appended.
        req2_new_skill = continue_request(s2, ctx, skill_context="SKILL-B")
        tail_b = [m["content"] for m in req2_new_skill[len(req1):] if isinstance(m.get("content"), str)]
        self.assertTrue(any(t.startswith(SKILL_BLOCK_HEADER) and "SKILL-B" in t for t in tail_b))

        # Identity change forces a clean rebuild (None).
        s2_changed = _minimal_state(s2["messages"], turn_id="t2", customer_ref="C999")
        self.assertIsNone(continue_request(s2_changed, ctx, skill_context="SKILL-A"))

    def test_calendar_is_omitted_without_date_context_and_added_on_callback_turn(self):
        s_plain = _minimal_state([HumanMessage(content="Giá AirPure X bao nhiêu em?",
                                               additional_kwargs={"turn_id": "t1"})])
        plan = SimpleNamespace(trimmed=[], over_budget=False)
        self.assertNotIn("calendar", application_data(s_plain, plan))

        s_date = _minimal_state([HumanMessage(content="Mai 10h gọi lại chị nhé.",
                                              additional_kwargs={"turn_id": "t1"})])
        self.assertIn("calendar", application_data(s_date, plan))

    def test_noop_continuation_fast_path_respects_pending_writes(self):
        ctx_crm = SimpleNamespace(final_continuation=True, crm_client=object())
        ctx_no_crm = SimpleNamespace(final_continuation=True, crm_client=None)

        browse = _minimal_state([
            HumanMessage(content="AirPure X giá bao nhiêu?", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="Dạ giá 4.890.000đ ạ.", additional_kwargs={"turn_id": "t1"}),
        ], turn_id="t2")
        self.assertIsNotNone(_noop_continuation_reply(browse, ctx_crm))
        self.assertIsNone(_noop_continuation_reply(browse, ctx_no_crm))

        # Already-created order (even with prior consent text) -> safe no-op closing.
        done_order = _minimal_state([
            HumanMessage(content="Lên đơn AirPure X cho chị luôn nhé.", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "oc1", "name": "order_create", "args": {}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(content=json.dumps({"ok": True, "data": {"order_id": "OD1"}}),
                        name="order_create", tool_call_id="oc1"),
            AIMessage(content="Dạ em đã lên đơn OD1 cho chị rồi ạ.", additional_kwargs={"turn_id": "t1"}),
        ], turn_id="t2")
        self.assertIsNotNone(_noop_continuation_reply(done_order, ctx_crm))

    def test_single_product_read_advice_avoids_llm_call_but_comparison_calls_llm(self):
        class CountingClient:
            def __init__(self):
                self.calls = 0

            async def acompletion(self, **kwargs):
                self.calls += 1
                return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                    "recommended_sku": "SKU-AP-Y", "alternative_skus": ["SKU-AP-X"],
                    "customer_chose_sku": None})}}])

        client = CountingClient()
        single = asyncio.run(read_advice(
            client, "fast",
            customer_text="AirPure Y giá bao nhiêu em?",
            reply="Dạ em gợi ý mẫu AirPure Y giá 5.200.000đ ạ.",
            turn_id="t1",
        ))
        self.assertEqual(client.calls, 0)
        self.assertEqual(single["recommended"], "SKU-AP-Y")

        multi = asyncio.run(read_advice(
            client, "fast",
            customer_text="So sánh AirPure X và AirPure Y giúp chị.",
            reply="Nhà có bé nhỏ em khuyên chọn AirPure Y thay vì AirPure X ạ.",
            turn_id="t2",
        ))
        self.assertEqual(client.calls, 1)
        self.assertEqual(multi["recommended"], "SKU-AP-Y")

    def test_perception_social_gate_skips_only_bare_farewells(self):
        self.assertFalse(_needs_llm_perception("Dạ cảm ơn em nhé."))
        self.assertFalse(_needs_llm_perception("Ok chào em ạ"))
        self.assertTrue(_needs_llm_perception("Để chị hỏi chồng đã."))
        self.assertTrue(_needs_llm_perception("Đắt quá em ơi."))
        self.assertTrue(_needs_llm_perception("Ok đặt luôn đi em."))
        self.assertTrue(_needs_llm_perception("Size 42 còn không?"))


class SystemicCCRTests(unittest.TestCase):
    def test_commerce_ref_candidates_extracts_orders_from_resolved_identity_match(self):
        state = {
            "turn_id": "call_1-t1",
            "orchestration": {"tool_outcomes": []},
            "tool_calls": [],
            "identity": {
                "status": "resolved",
                "customer_ref": "C020",
                "matches": [{
                    "customer_ref": "C020",
                    "customer_data": {
                        "orders": [{"order_id": "SRC-OD-C020-01", "sku": "SKU-JK-WND", "status": "delivered"}]
                    },
                }],
            },
        }
        refs = commerce_ref_candidates(state, TurnSource("s1", "call_1-t1", date(2026, 10, 27)))
        self.assertEqual([r.payload["external_id"] for r in refs], ["SRC-OD-C020-01"])

    def test_brief_retains_promo_code_and_objection_past_eight_facts(self):
        profile_data = {
            f"extra_{i}": {"value": f"v{i}", "status": "usable"} for i in range(6)
        }
        profile_data.update({
            "product_advised": {"value": "SKU-AP-X", "status": "usable"},
            "size": {"value": "42", "status": "usable"},
            "color": {"value": "den", "status": "usable"},
            "promo_code": {"value": "GIFT-FILTER", "status": "usable"},
            "objection": {"value": "cho_xac_minh", "status": "usable"},
            "blocker": {"value": "can hoi chong", "status": "usable"},
        })
        state = {
            "identity": {"status": "resolved", "customer_ref": "C001"},
            "perception": {"intent": "tu_van", "entities": []},
            "retrieval_context": {
                "profile": {"data": profile_data, "must_not_ask": [], "stale_warnings": [], "open_questions": []},
                "episodic": {"items": [{"session_id": "s1", "date": "2026-10-15", "summary": "Tư vấn"}]},
                "commerce": {"quotes_history": [], "orders": [], "journeys": []},
            },
        }
        brief = compact_call_brief(state)
        for key in ("promo_code", "objection", "blocker", "product_advised", "size", "color"):
            self.assertIn(key, brief["profile_facts"])

    def test_resume_plan_surfaces_prior_concern_promo_and_order_without_leaking_on_new_product(self):
        brief = {
            "identity_status": "resolved",
            "is_returning": True,
            "products_advised": [
                {"sku": "SKU-AP-X", "price_quoted_vnd": 4_890_000, "quoted_on": "2026-10-16",
                 "promo_code": "GIFT-FILTER"}
            ],
            "profile_facts": {
                "product_advised": {"value": "SKU-AP-X"},
                "promo_code": {"value": "GIFT-FILTER"},
                "objection": {"value": "cho_xac_minh"},
            },
            "continuity_anchor": {"product": "SKU-AP-X", "concern": ["cho_xac_minh"]},
        }
        returning = _minimal_state([
            HumanMessage(content="Chị gọi lại vụ cái máy hôm trước, quà tặng màng lọc còn không em?",
                         additional_kwargs={"turn_id": "t1"})
        ], call_brief=brief)
        plan = resume_plan(returning)
        self.assertIsNotNone(plan)
        self.assertEqual(plan["promo_code"], "GIFT-FILTER")
        self.assertEqual(plan["prior_concern"], ["chờ xác minh"])
        self.assertIn("continuity_anchor", conversation_brief(returning))

        # Switching to a different product must NOT carry over old quote/concern.
        switched = _minimal_state([
            HumanMessage(content="Hôm trước chị hỏi máy khác, nay cho chị hỏi AirPure Y giá sao em?",
                         additional_kwargs={"turn_id": "t1"})
        ], call_brief=brief)
        self.assertIsNone(resume_plan(switched))


if __name__ == "__main__":
    unittest.main()
