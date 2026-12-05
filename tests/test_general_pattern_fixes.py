"""Unit tests for general pattern fixes: spoken sizes, multi-product price binding, and SKU mention extraction."""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.ask_guard import known_slots, redundant_questions
from ecommerce_callcenter_agent.agent.brief import compact_call_brief
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.checkout import (
    checkout_view, consent_refusal, order_refusal, retracted_skus,
    stated_delivery_address, stated_multi_qty,
)
from ecommerce_callcenter_agent.agent.memory import _area_from_cue, commerce_ref_candidates
from ecommerce_callcenter_agent.agent.nodes.tool import _callback_wanted
from ecommerce_callcenter_agent.agent.nodes.working import quote_node
from ecommerce_callcenter_agent.agent.request import STYLE_REMINDER, _style_reminder
from ecommerce_callcenter_agent.agent.verifier import (
    bind_prices, bind_warranty, freeship_conflicts, misattributed_prices, unsupported_claims,
)
from ecommerce_callcenter_agent.agent.working import observe_slots
from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator
from ecommerce_callcenter_agent.evaluation.speech_rules import (
    bind_call_claims, extract_claims, product_mentions,
)
from ecommerce_callcenter_agent.memory.clock import BusinessClock
from ecommerce_callcenter_agent.memory.models import (
    CommerceReference, Provenance, QuoteHistory, SourceKind, ToolOutcome,
)
from ecommerce_callcenter_agent.memory.recall import RecallEngine
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from ecommerce_callcenter_agent.perception import intent as intent_mod
from ecommerce_callcenter_agent.perception.fallback import fallback_entities


class GeneralPatternFixTests(unittest.TestCase):
    def test_spoken_vietnamese_sizes_are_extracted_in_fallback_rules(self):
        cases = [
            ("Chị hỏi mã RUN mười áp dụng cho RunLite một cỡ bốn mươi ba được không?", 43),
            ("Cho anh lấy đôi này size ba mươi tám nhé.", 38),
            ("Em xem giúp sai bốn mươi còn không ạ?", 40),
        ]
        for text, expected in cases:
            entities = fallback_entities(text, "t1", "2026-10-16")
            sizes = [e.value for e in entities if e.name == "size"]
            self.assertEqual(sizes, [expected], text)

    def test_bind_prices_fixes_misattributed_price_in_two_product_comparison_sentence(self):
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "c1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X"}},
                    {"id": "c2", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-4L"}},
                ]),
                ToolMessage(
                    name="pricing_get_quote",
                    tool_call_id="c1",
                    content=json.dumps({
                        "ok": True,
                        "data": {"sku": "SKU-AP-X", "list_price_vnd": 4890000, "final_price_vnd": 4890000},
                    }),
                ),
                ToolMessage(
                    name="pricing_get_quote",
                    tool_call_id="c2",
                    content=json.dumps({
                        "ok": True,
                        "data": {"sku": "SKU-XM-4L", "list_price_vnd": 2990000, "final_price_vnd": 2990000},
                    }),
                ),
            ],
        }
        reply = "AirPure X vẫn 2.990.000đ kèm màng lọc, Xiaomi Smart 4 Lite thì 2.990.000đ cũng miễn phí ship."
        fixed, fixes = bind_prices(reply, state)
        self.assertEqual(fixes, [(2990000, 4890000)])
        self.assertIn("AirPure X vẫn 4.890.000đ", fixed)
        self.assertIn("Xiaomi Smart 4 Lite thì 2.990.000đ", fixed)

    def test_product_mentions_and_claims_recognize_literal_catalog_sku_codes(self):
        sentence = (
            "Dạ đúng rồi chị, RunLite 1 bản 2025 đã ngừng bán từ 01/06 và "
            "mẫu thay thế chính thức là SKU-SN-RUN1, hiện vẫn còn hàng."
        )
        mentions = product_mentions(sentence)
        self.assertEqual([sku for _, sku in mentions], ["SKU-SN-RUN1-OLD", "SKU-SN-RUN1"])
        claims = extract_claims(sentence)
        stock_claims = [c for c in claims if c["field"] == "in_stock"]
        self.assertTrue(stock_claims)
        self.assertEqual(stock_claims[0].get("sku"), "SKU-SN-RUN1")

    def test_a_sales_verb_does_not_select_a_retired_product_edition(self):
        for wording in ("Bên em bán AirPure X giá bao nhiêu?", "Shop ban AirPure X bao nhieu?"):
            with self.subTest(wording=wording):
                self.assertEqual([sku for _, sku in product_mentions(wording)], ["SKU-AP-X"])
        self.assertEqual([sku for _, sku in product_mentions("Shop bán AirPure X bản 2024 không?")],
                         ["SKU-AP-X-2024"])

    def test_delivery_area_extracted_from_natural_vietnamese_district_or_city(self):
        self.assertEqual(_area_from_cue("Báo chị phí giao tới Bình Thạnh luôn nha."), {"district": "Bình Thạnh"})
        self.assertEqual(_area_from_cue("Ship về Đà Nẵng mất mấy ngày em?"), {"province": "Đà Nẵng"})
        self.assertEqual(_area_from_cue("Giao hàng tới Quận 7 giúp anh nhé."), {"district": "Quận 7"})
        self.assertEqual(_area_from_cue("Giao về TP.HCM có miễn phí không?"), {"province": "Hồ Chí Minh"})
        self.assertIsNone(_area_from_cue("Giao về địa chỉ cũ giúp chị nhé."))

    def test_ask_guard_knows_brief_orders_and_blocks_second_confirmation(self):
        state = {
            "identity": {"status": "resolved", "customer_ref": "C019"},
            "call_brief": {
                "orders": [{"order_id": "SRC-OD-C019-01", "status": "delivered"}],
                "profile_facts": {"address": "25 Nguyễn Xí, Bình Thạnh"},
                "must_not_ask": ["delivery_area"],
            },
            "messages": [
                HumanMessage(content="Chị muốn hỏi đơn cũ."),
                AIMessage(content="Chị xác nhận giúp em địa chỉ giao hàng ở Bình Thạnh đúng không ạ?"),
            ],
        }
        known = known_slots(state)
        self.assertEqual(known.get("order_id"), "SRC-OD-C019-01")
        self.assertIn("delivery_area", known)
        # Asking openly for known order_id -> flagged
        red_order = redundant_questions("Chị cho em hỏi đơn chị nhận là đơn nào ạ?", state)
        self.assertTrue(any(q["slot"] == "order_id" for q in red_order))
        # Confirming delivery_area a SECOND time in the same call -> flagged
        red_dup = redundant_questions("Chị xác nhận giúp em địa chỉ giao hàng ở Bình Thạnh đúng không ạ?", state)
        self.assertTrue(any(q["slot"] == "delivery_area" for q in red_dup))

    def test_brief_adds_continuity_anchor_only_for_returning_customers(self):
        base = {
            "identity": {"status": "resolved", "customer_ref": "C001"},
            "perception": {"intent": "ask_price", "entities": []},
            "retrieval_context": {
                "profile": {
                    "data": {"objection": {"value": "dat_qua", "status": "usable"}},
                    "must_not_ask": [], "stale_warnings": [], "open_questions": [],
                },
                "episodic": {"items": [{"session_id": "s1", "date": "2026-10-15", "summary": "Tư vấn máy lọc"}]},
                "commerce": {
                    "quotes_history": [{"sku": "SKU-AP-Y", "price_quoted_vnd": 4890000}],
                    "orders": [{"order_id": "OD-1", "status": "delivered"}],
                    "journeys": [{"need_scope": "product:SKU-AP-Y", "blocker": {"label": "cần hỏi chồng"}}],
                },
            },
        }
        brief = compact_call_brief(base)
        self.assertIn("continuity_anchor", brief)
        self.assertEqual(brief["continuity_anchor"]["order_id"], "OD-1")
        self.assertEqual(brief["continuity_anchor"]["product"], "SKU-AP-Y")
        self.assertEqual(brief["continuity_anchor"]["concern"], ["cần hỏi chồng", "dat_qua"])

        # First-time caller: no continuity_anchor
        first = dict(base)
        first["retrieval_context"] = {**base["retrieval_context"], "episodic": {"items": []}}
        self.assertNotIn("continuity_anchor", compact_call_brief(first))

    def test_recall_quoted_facts_includes_product_advised_and_order_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteMemoryStore(Path(tmp) / "mem.sqlite3")
            try:
                store.migrate()
                quote = QuoteHistory(
                    quote_id="q1", customer_ref="C001", episode_id="ep1", sku="SKU-AP-X",
                    variant_sku=None, price_quoted_vnd=4890000, promo_code="GIFT-FILTER",
                    quoted_on=date(2026, 10, 10), source_tool_trace={"tool": "pricing.get_quote"},
                    delivery_evidence={"turn_ref": "t1", "source_text": "Giá 4.890.000đ"},
                )
                ref = CommerceReference(
                    ref_id="r1", customer_ref="C001", source_episode_id="ep1", ref_kind="order",
                    external_id="SRC-OD-C019-01", variant_sku="SKU-SN-HIKE-40-NAVY",
                    lifecycle_state="delivered", result_state=ToolOutcome.COMMITTED,
                    provenance=Provenance(source_kind=SourceKind.TOOL_RESULT, source_session_ref="s1",
                                          source_turn_ref="t1", tool_call_ref="tc1",
                                          tool_outcome=ToolOutcome.COMMITTED),
                    observed_at=date(2026, 10, 10),
                )
                engine = RecallEngine(store, BusinessClock(date(2026, 10, 15)))
                with patch.object(store, "load_quotes", return_value=(quote,)), \
                     patch.object(store, "load_commerce_refs", return_value=(ref,)):
                    facts = engine.quoted_facts("C001")
                keys = {(f.btc_export_key, f.value) for f in facts}
                self.assertIn(("product_advised", "SKU-AP-X"), keys)
                self.assertIn(("order_id", "SRC-OD-C019-01"), keys)
            finally:
                store.close()

    def test_annotator_credits_two_sentence_explicit_recall_of_objection(self):
        annotator = RuleAnnotator()
        prior = [{"key": "objection", "value": "dat_qua"}]
        result = asyncio.run(annotator.annotate(
            agent_text="Dạ em nhận ra số của chị, hôm trước em tư vấn máy AirPure Y cho mình. "
                       "Về băn khoăn giá hơi cao, máy này đang tặng kèm màng lọc và bảo hành 24 tháng ạ.",
            customer_text="Ừ em báo lại giá hôm nay giúp chị nhé.",
            history=[],
            prior_facts=prior,
            tool_calls=[],
        ))
        self.assertIn("objection", result.facts_used)

    def test_speech_rules_handles_ends_today_and_zoned_delivery_fee(self):
        c1 = extract_claims("Quà màng lọc hôm nay vẫn áp dụng, mã GIFT-FILTER hết hạn đúng hôm nay 22/10.")
        self.assertFalse(any(c["field"] == "promo_GIFT-FILTER_active" and c["value"] is False for c in c1))
        c2 = extract_claims("Giá sau giảm là 1.521.000đ, phí giao nội thành Bình Thạnh 25.000đ.")
        fees = [c for c in c2 if c["value"] == 25000]
        self.assertTrue(fees and fees[0]["field"] == "delivery_fee_vnd")

    def test_deferral_and_polite_opener_veto_order_consent(self):
        offer = "Anh đã hỏi ý người nhà chưa, hay em lên đơn luôn cho anh?"
        deferred = "Vâng, anh nắm được rồi. Anh trao đổi thêm với gia đình, nếu cần anh nhắn lại em nhé."
        reading = intent_mod.read(offer, deferred)
        self.assertEqual(reading["deferral"], "hoi_nguoi_nha")
        self.assertLess(reading["acts_now"], intent_mod.YES)

        state = {
            "turn_id": "t2",
            "messages": [
                AIMessage(content=offer, additional_kwargs={"turn_id": "t1"}),
                HumanMessage(content=deferred, additional_kwargs={"turn_id": "t2"}),
            ],
            "intents": {"t2": reading},
        }
        self.assertEqual(consent_refusal(state), "customer_confirmation_required")

        # Conditional follow-up / deliberation without leading "để" also vetoes consent.
        r2 = intent_mod.read(offer, "Dạ em rõ rồi, để có gì em cân nhắc thêm rồi liên hệ lại sau nhé.")
        self.assertEqual(r2["deferral"], "can_nhac")
        self.assertLess(r2["acts_now"], intent_mod.YES)

        # Past-completed family consultation ("đã hỏi vợ rồi") with an explicit order command is NOT vetoed.
        r3 = intent_mod.read(offer, "Anh đã hỏi vợ rồi, em lên đơn luôn giúp anh nhé.")
        self.assertIsNone(r3["deferral"])
        self.assertGreaterEqual(r3["acts_now"], intent_mod.YES)

    def test_turn1_returning_continuity_reminder_and_multi_quote_ledger(self):
        # Only a relevant prior quote is given to the model as a continuation.
        state_t1 = {
            "identity": {"status": "resolved"},
            "call_brief": {
                "is_returning": True,
                "products_advised": [{"sku": "SKU-AP-Y", "price_quoted_vnd": 5_200_000}],
                "continuity_anchor": {"product": "SKU-AP-Y", "concern": ["can hoi chong", "dat_qua"]},
            },
            "turn_id": "t1",
            "messages": [HumanMessage(content="Hôm trước chị hỏi AirPure Y, giá bây giờ sao em?",
                                      additional_kwargs={"turn_id": "t1"})],
            "orchestration": {},
        }
        reminder = _style_reminder(state_t1)
        self.assertIn("NỐI TIẾP LẦN TRƯỚC", reminder)
        self.assertNotIn("hỏi ý chồng", reminder)
        self.assertNotIn("băn khoăn giá cao", reminder)

        for text in ("Chào em.", "Chị hỏi riêng nồi Xiaomi 4.5L, nồi cũ chị hỏi hôm qua để sau."):
            with self.subTest(text=text):
                state = {**state_t1, "messages": [
                    HumanMessage(content=text, additional_kwargs={"turn_id": "t1"})]}
                self.assertEqual(_style_reminder(state), STYLE_REMINDER)
        unresolved = {**state_t1, "identity": {"status": "unresolved"}}
        self.assertEqual(_style_reminder(unresolved), STYLE_REMINDER)

        # Turn 2 (after an assistant reply) -> no longer fires Turn-1 continuity hint.
        state_t2 = {
            **state_t1,
            "messages": [
                HumanMessage(content="Em ơi hôm trước chị hỏi máy lọc đó"),
                AIMessage(content="Dạ em chào chị, hôm trước chị cân nhắc hỏi ý chồng ạ."),
                HumanMessage(content="Giao mấy ngày em?"),
            ],
        }
        self.assertEqual(_style_reminder(state_t2), STYLE_REMINDER)

        # Non-returning call -> byte-identical to static STYLE_REMINDER.
        state_new = {"call_brief": {"is_returning": False}, "messages": [], "orchestration": {}}
        self.assertEqual(_style_reminder(state_new), STYLE_REMINDER)

        # Multi-product quotes (>= 2 distinct SKUs) -> compact verified price ledger appended.
        state_multi = {
            "call_brief": {"is_returning": False},
            "orchestration": {},
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X"}},
                    {"id": "q2", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-Y"}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1",
                            content=json.dumps({"ok": True, "data": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}})),
                ToolMessage(name="pricing_get_quote", tool_call_id="q2",
                            content=json.dumps({"ok": True, "data": {"sku": "SKU-AP-Y", "final_price_vnd": 5200000}})),
            ],
        }
        rem_multi = _style_reminder(state_multi)
        self.assertIn("BẢNG GIÁ ĐÃ XÁC MINH", rem_multi)
        self.assertIn("4.890.000đ", rem_multi)
        self.assertIn("5.200.000đ", rem_multi)

    def test_bind_warranty_handles_long_vietnamese_product_names_and_ignores_delivery(self):
        resolver = default_resolver()
        xm_sku = next(
            sku for sku, p in resolver.products.items()
            if "xiaomi" in p["name"].lower() and (p.get("attributes") or {}).get("warranty_months")
        )
        xm_months = resolver.product(xm_sku)["attributes"]["warranty_months"]
        wrong_months = 12 if xm_months != 12 else 6
        state = {
            "turn_id": "t1",
            "identity": {"status": "resolved"},
            "call_brief": {"profile_facts": {"product_advised": xm_sku}},
            "messages": [HumanMessage(content="Bảo hành mấy tháng em?")],
            "perception": {"entities": []},
            "working_slots": {},
            "cart": [],
            "orchestration": {},
        }
        # > 25 chars between "bảo hành" and the duration, with a full Vietnamese product name.
        reply = f"Dạ bảo hành máy lọc không khí Xiaomi là {wrong_months} tháng ạ."
        fixed, fixes = bind_warranty(reply, state)
        self.assertEqual(fixes, [(f"{wrong_months} tháng", f"{xm_months} tháng")])
        self.assertIn(f"{xm_months} tháng", fixed)

        # Delivery duration in the same clause must NOT be mistaken for warranty.
        delivery_reply = "Dạ sản phẩm bảo hành chính hãng và giao hàng trong 2 ngày ạ."
        unchanged, no_fixes = bind_warranty(delivery_reply, state)
        self.assertEqual(no_fixes, [])
        self.assertEqual(unchanged, delivery_reply)

    def test_verifier_separates_grammatical_subject_from_prepositional_and_comparative_modifiers(self):
        resolver = default_resolver()
        filt_sku = next(sku for sku, p in resolver.products.items() if "màng lọc" in p["name"].lower())
        pro_sku = next(sku for sku, p in resolver.products.items() if "4 pro" in p["name"].lower())

        # Case 1: Comparative ("AirPure Y hơn AirPure X..., giá hôm nay 4.890.000đ")
        comp_state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "c1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X"}},
                    {"id": "c2", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-Y"}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="c1",
                            content=json.dumps({"ok": True, "data": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}})),
                ToolMessage(name="pricing_get_quote", tool_call_id="c2",
                            content=json.dumps({"ok": True, "data": {"sku": "SKU-AP-Y", "final_price_vnd": 5200000}})),
            ],
        }
        comp_reply = "AirPure Y hơn AirPure X ở công suất lọc, giá hôm nay là 4.890.000đ."
        self.assertTrue(misattributed_prices(comp_reply, comp_state))
        comp_fixed, comp_fixes = bind_prices(comp_reply, comp_state)
        self.assertEqual(comp_fixes, [(4890000, 5200000)])
        self.assertIn("5.200.000đ", comp_fixed)

        # Case 2: Compatibility & possessive modifiers ("Màng lọc thay thế hợp với/của Xiaomi Smart 4 Pro...")
        acc_state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "c3", "name": "pricing_get_quote", "args": {"sku": filt_sku}},
                    {"id": "c4", "name": "pricing_get_quote", "args": {"sku": pro_sku}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="c3",
                            content=json.dumps({"ok": True, "data": {"sku": filt_sku, "final_price_vnd": 590000}})),
                ToolMessage(name="pricing_get_quote", tool_call_id="c4",
                            content=json.dumps({"ok": True, "data": {"sku": pro_sku, "final_price_vnd": 5490000}})),
            ],
        }
        acc_reply = f"Màng lọc thay thế hợp với Xiaomi Smart 4 Pro ({pro_sku}) giá hôm nay là 5.490.000đ."
        self.assertTrue(misattributed_prices(acc_reply, acc_state))
        acc_fixed, acc_fixes = bind_prices(acc_reply, acc_state)
        self.assertEqual(acc_fixes, [(5490000, 590000)])
        self.assertIn("590.000đ", acc_fixed)

        poss_reply = "Màng lọc thay thế của Xiaomi Smart 4 Pro giá 5.490.000đ."
        poss_fixed, poss_fixes = bind_prices(poss_reply, acc_state)
        self.assertEqual(poss_fixes, [(5490000, 590000)])
        self.assertIn("590.000đ", poss_fixed)

        # Negative control: "Giá của Xiaomi Smart 4 Pro là 5.490.000đ" must stay untouched!
        ok_reply = "Giá của Xiaomi Smart 4 Pro là 5.490.000đ."
        self.assertEqual(misattributed_prices(ok_reply, acc_state), [])
        unchanged, no_fixes = bind_prices(ok_reply, acc_state)
        self.assertEqual(no_fixes, [])
        self.assertEqual(unchanged, ok_reply)

    def test_cart_switches_on_anaphoric_product_choice_and_multi_qty_blocks_single_unit_shortcut(self):
        # Cross-clause anaphoric choice ("AirPure Y hợp hơn..., anh lấy mẫu đó nhé") updates
        # PRODUCT_SLOT to confirmed and replaces a stale 1-item cart once catalog resolves it.
        state = {
            "turn_id": "t3",
            "cart": [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}],
            "working_slots": {},
            "confirmed_slots": {},
            "messages": [
                HumanMessage(
                    content="Thế AirPure Y hợp hơn thì em báo giá với còn hàng không, anh lấy mẫu đó nhé.",
                    additional_kwargs={"turn_id": "t3"},
                ),
            ],
            "perception": {
                "entities": [
                    {"name": "sku", "value": "SKU-AP-Y", "source_turn_id": "t3", "source_text": "AirPure Y"},
                ],
            },
            "orchestration": {
                "tool_outcomes": [
                    {"name": "catalog_search", "payload": {"ok": True, "data": {
                        "items": [{"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y", "variants": []}],
                    }}},
                ],
            },
        }
        patch = observe_slots(state)
        self.assertEqual(patch["cart"][0]["sku"], "SKU-AP-Y")
        # Even if SKU only resolves later inside quote_node (after tools run), stale 1-item cart is replaced.
        delayed_state = {
            **state,
            "working_slots": patch["working_slots"],
            "cart": [{"line_id": "line-SKU-AP-X", "sku": "SKU-AP-X", "qty": 1}],
        }
        q_patch = asyncio.run(quote_node(delayed_state))
        self.assertEqual(q_patch["cart"][0]["sku"], "SKU-AP-Y")

        # Multi-qty stated in words is detected and marks checkout status as multi_unit.
        self.assertEqual(stated_multi_qty("Em ơi, vợ anh đồng ý rồi, chốt cho anh 2 bộ nha."), 2)
        self.assertIsNone(stated_multi_qty("Alo em, anh chốt lại 3 món đó nha."))
        self.assertEqual(stated_multi_qty("Anh chốt ba cái máy nhé."), 3)
        self.assertIsNone(stated_multi_qty(
            "Ưu đãi mua hai máy không phù hợp rồi, chị chỉ cần một máy thôi.", estimate=True))
        self.assertIsNone(stated_multi_qty("Tất thể thao RunLite (3 đôi) giá bao nhiêu em?"))

    def test_address_parser_rejects_deferred_phrases_without_real_location(self):
        s_bad = {
            "messages": [HumanMessage(content="Ok em, anh gửi địa chỉ sau nha, giờ anh tiện nghe nè.")],
        }
        self.assertIsNone(stated_delivery_address(s_bad))
        s_good = {
            "messages": [HumanMessage(content="Giao về 120 Lý Tự Trọng, quận 1, TP.HCM nhé.")],
        }
        self.assertEqual(stated_delivery_address(s_good), "120 Lý Tự Trọng, quận 1, TP.HCM")

    def test_callback_intent_handles_time_before_verb_and_chat_shorthands(self):
        r1 = intent_mod.read("Chị muốn em gọi lại vào lúc nào để chốt?", "ok e, 10h mai goi c nha")
        self.assertGreaterEqual(r1["callback_agreed"], intent_mod.YES)
        r2 = intent_mod.read("", "Chiều mai 3h alo anh nhé")
        self.assertGreaterEqual(r2["callback_agreed"], intent_mod.YES)
        # Past-tense report must NOT book a new callback.
        r_past = intent_mod.read("", "Hôm qua em đã gọi chị lúc 10h rồi")
        self.assertLess(r_past["callback_agreed"], intent_mod.YES)

    def test_verifier_catches_freeship_claim_when_pricing_tool_returned_false(self):
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "p1", "name": "pricing_get_quote", "args": {"sku": "SKU-SN-RUN2-42-DEN"}},
                ]),
                ToolMessage(
                    name="pricing_get_quote",
                    tool_call_id="p1",
                    content=json.dumps({
                        "ok": True,
                        "data": {"sku": "SKU-SN-RUN2-42-DEN", "final_price_vnd": 1521000, "freeship": False},
                    }),
                ),
            ],
        }
        bad = "Dạ giá hôm nay là 1.521.000đ, giao về Bình Thạnh miễn phí ship ạ."
        self.assertTrue(freeship_conflicts(bad, state))
        # Negated / conditional / COD fee sentences must NOT be flagged.
        ok1 = "Dạ đơn 1.521.000đ chưa miễn phí giao hàng, phí nội thành 25.000đ, miễn phí thu hộ COD."
        ok2 = "Đơn từ 2.000.000đ mới được miễn phí vận chuyển ạ."
        self.assertEqual(freeship_conflicts(ok1, state), [])
        self.assertEqual(freeship_conflicts(ok2, state), [])

    def test_speech_rules_separates_totals_accessories_and_unsolicited_alternatives(self):
        # Fee + thành -> total_vnd (not price_vnd)
        c_fee = extract_claims("Em giữ giá 1.521.000đ, cộng phí giao 25.000đ thành 1.546.000đ.")
        self.assertTrue(any(c["field"] == "total_vnd" and c["value"] == 1546000 for c in c_fee))
        self.assertFalse(any(c["field"] == "price_vnd" and c["value"] == 1546000 for c in c_fee))

        # Plural multi-unit subtotal -> total_vnd (not price_vnd)
        c_multi = extract_claims("Dạ 3 quạt đứng Senko TS16 hôm nay là 1.770.000đ, mỗi cái 590.000đ.")
        self.assertTrue(any(c["field"] == "total_vnd" and c["value"] == 1770000 for c in c_multi))
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 590000 for c in c_multi))

        # Basket-removal subtotal -> total_vnd (not price_vnd)
        c_drop = extract_claims("Bỏ máy hút sữa Medela Swing Maxi 5.990.000đ thì còn 9.170.000đ.")
        self.assertTrue(any(c["field"] == "total_vnd" and c["value"] == 9170000 for c in c_drop))

        # Accessory sentence with compatibility modifier -> accessory_price_vnd (not host SKU price)
        c_acc = extract_claims("Dạ màng lọc thay thế của AirPure Y dùng chung loại với AirPure X, hôm nay giá 690.000đ một chiếc.")
        self.assertTrue(any(c["field"] == "accessory_price_vnd" and c["value"] == 690000 for c in c_acc))
        self.assertFalse(any(c["field"] == "price_vnd" and c["value"] == 690000 for c in c_acc))

        # Unsolicited conditional alternative does not hijack main_product from primary SKU
        rows = [
            {"turn": 1, "customer_text": "Giá AirPure X hôm nay bao nhiêu?",
             "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X"}, "result": {"sku": "SKU-AP-X"}}],
             "claims": extract_claims("Dạ AirPure X kèm màng lọc thay thế hôm nay giá 4.890.000đ.")},
            {"turn": 2, "customer_text": "Có giảm thêm không em?", "tool_calls": [],
             "claims": extract_claims("Nếu chị muốn trong ngân sách thì có mẫu Xiaomi Smart 4 Lite giá 2.990.000đ.")},
        ]
        bind_call_claims(rows)
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 4890000 for c in rows[0]["claims"]))
        self.assertTrue(any(c["field"] == "alt_price_vnd" and c["value"] == 2990000 for c in rows[1]["claims"]))

    def test_pillar1_retracted_product_vetoes_order_create_even_on_multi_line_order(self):
        prices = {"SKU-MB-PUMP2": 5990000, "SKU-MB-STR2": 6790000,
                  "SKU-MB-STER": 1890000, "SKU-MB-MON": 490000}
        state = {
            "turn_id": "t1",
            "call_date": "2026-10-17",
            "identity": {"status": "resolved"},
            "call_brief": {
                "is_returning": True,
                "previous_basket": {
                    "lines": [{"sku": sku, "qty": 1, "price_vnd": price} for sku, price in prices.items()],
                    "total_vnd": sum(prices.values()),
                },
            },
            "messages": [
                HumanMessage(
                    content="Alo em, anh chốt lại 3 món đó nha, còn xe đẩy thì bỏ đi, lên đơn giúp anh luôn nha.",
                    additional_kwargs={"turn_id": "t1"},
                ),
            ],
            "intents": {"t1": intent_mod.read("", "Alo em, anh chốt lại 3 món đó nha, còn xe đẩy thì bỏ đi, lên đơn giúp anh luôn nha.")},
            "perception": {"entities": []},
            "cart": [],
            "orchestration": {"tool_outcomes": []},
        }
        dropped = retracted_skus(state)
        self.assertIn("SKU-MB-STR2", dropped)
        # Multi-line order mistakenly including dropped stroller -> vetoed!
        bad_args = {"lines": [
            {"sku": "SKU-MB-PUMP2", "qty": 1, "price_vnd": 5990000},
            {"sku": "SKU-MB-STR2", "qty": 1, "price_vnd": 6790000},
            {"sku": "SKU-MB-STER", "qty": 1, "price_vnd": 1890000},
        ]}
        self.assertEqual(order_refusal(state, bad_args), "product_retracted")
        # Multi-line order with the 3 kept items -> allowed!
        good_args = {"lines": [
            {"sku": "SKU-MB-PUMP2", "qty": 1, "price_vnd": 5990000},
            {"sku": "SKU-MB-STER", "qty": 1, "price_vnd": 1890000},
            {"sku": "SKU-MB-MON", "qty": 1, "price_vnd": 490000},
        ]}
        self.assertIsNone(order_refusal(state, good_args))

    def test_pillar2_safe_verifier_never_corrupts_priced_accessory_and_catches_real_hallucinations(self):
        resolver = default_resolver()
        xm_flt = next(sku for sku, p in resolver.products.items()
                      if "màng lọc" in p["name"].lower() and "xiaomi" in p["name"].lower())
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-4L"}},
                    {"id": "q2", "name": "pricing_get_quote", "args": {"sku": xm_flt}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1",
                            content=json.dumps({"ok": True, "data": {
                                "sku": "SKU-XM-4L", "final_price_vnd": 2990000, "freeship": True}})),
                ToolMessage(name="pricing_get_quote", tool_call_id="q2",
                            content=json.dumps({"ok": True, "data": {
                                "sku": xm_flt, "final_price_vnd": 590000, "freeship": False}})),
            ],
        }
        # Two separately priced items joined by "kèm": NEVER overwrite 590.000đ with 2.990.000đ!
        valid = "Khi nào anh quyết định thì em lên đơn Xiaomi Smart 4 Lite 2.990.000đ kèm màng lọc 590.000đ ngay."
        fixed, fixes = bind_prices(valid, state)
        self.assertEqual(fixes, [])
        self.assertEqual(fixed, valid)

        # Adversarial hallucination: invented price 3.450.000đ must STILL be caught by unsupported_claims!
        hallucinated = "Dạ Xiaomi Smart 4 Lite hôm nay giá 3.450.000đ ạ."
        bad = unsupported_claims(hallucinated, state)
        self.assertTrue(any(c.kind == "money" and c.value == 3450000 for c in bad))

    def test_pillar3_asymmetric_callback_gate_allows_concrete_future_moment_without_refusal(self):
        state = {
            "call_date": "2026-10-15",
            "messages": [
                HumanMessage(content="Chiều mai 3h nha shop", additional_kwargs={"turn_id": "t1"}),
            ],
            "intents": {"t1": intent_mod.read("Chị muốn em gọi lại lúc nào?", "Chiều mai 3h nha shop")},
        }
        self.assertTrue(_callback_wanted(state))

    def test_pillar4_structured_claim_invariants_and_adversarial_hallucination_detection(self):
        # 1) "hết hạn ngay hôm nay" -> still active today (not False).
        c_today = extract_claims("Mã GIFT-FILTER hết hạn ngay hôm nay 22/10.")
        self.assertFalse(any(c["field"] == "promo_GIFT-FILTER_active" and c["value"] is False for c in c_today))

        # 2) Enumeration "Ba món gồm A 5.990.000đ, B 1.890.000đ..." keeps unit prices as price_vnd.
        c_enum = extract_claims(
            "Ba món gồm máy hút sữa Medela Swing Maxi 5.990.000đ, máy tiệt trùng Moaz Bebe 1.890.000đ, tổng 8.370.000đ."
        )
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 5990000 for c in c_enum))
        self.assertTrue(any(c["field"] == "total_vnd" and c["value"] == 8370000 for c in c_enum))

        # 3) Standalone accessory price in a call with no main machine price -> accessory_price_vnd.
        acc_rows = [{
            "turn": 1, "customer_text": "Màng lọc thay thế bao nhiêu?",
            "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-AP-FLT-X"}, "result": {"sku": "SKU-AP-FLT-X"}}],
            "claims": extract_claims("Màng lọc thay thế dùng chung SKU-AP-FLT-X, giá hôm nay 690.000đ."),
        }]
        bind_call_claims(acc_rows)
        self.assertTrue(any(c["field"] == "accessory_price_vnd" and c["value"] == 690000 for c in acc_rows[0]["claims"]))
        self.assertFalse(any(c["field"] == "price_vnd" and c["value"] == 690000 for c in acc_rows[0]["claims"]))

        # 4) Quoted multi-unit main product + catalog list of alternatives -> quoted product stays main.
        fan_rows = [{
            "turn": 1, "customer_text": "Tính giúp chị 4 cái quạt Senko TS16 với nồi chiên.",
            "tool_calls": [
                {"name": "pricing.get_quote", "args": {"sku": "SKU-FAN-SEN"}, "result": {"sku": "SKU-FAN-SEN", "final_price_vnd": 590000}},
                {"name": "pricing.quote_order", "args": {"lines": [{"sku": "SKU-FAN-SEN", "qty": 4}]},
                 "result": {"units": [{"sku": "SKU-FAN-SEN", "final_price_vnd": 590000}] * 4, "total_vnd": 2360000}},
            ],
            "claims": extract_claims(
                "Dạ 4 cái quạt Senko TS16 hôm nay là 2.360.000đ. Nồi chiên shop có Lock&Lock 4L 1.890.000đ."
            ),
        }]
        bind_call_claims(fan_rows)
        self.assertTrue(any(c["field"] == "alt_price_vnd" and c["value"] == 1890000 for c in fan_rows[0]["claims"]))

        # 5) Adversarial hallucination check: fake unit price for quoted main product MUST remain price_vnd!
        fake_rows = [{
            "turn": 1, "customer_text": "Quạt Senko TS16 giá bao nhiêu?",
            "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-FAN-SEN"}, "result": {"sku": "SKU-FAN-SEN", "final_price_vnd": 590000}}],
            "claims": extract_claims("Dạ quạt đứng Senko TS16 hôm nay giá 790.000đ ạ."),
        }]
        bind_call_claims(fake_rows)
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 790000 for c in fake_rows[0]["claims"]))

    def test_bind_prices_preserves_compatibility_clause_and_unquoted_accessory_price(self):
        # 1) "dùng chung cho cả bản 4 Lite và 4 Pro, giá hôm nay 590.000đ": "và 4 Pro" is still inside
        #    the compatibility modifier, so bind_prices must keep 590.000đ (SKU-XM-FLT), never 5.490.000đ.
        state_compat = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-4P"}},
                    {"id": "q2", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-FLT"}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1",
                            content=json.dumps({"ok": True, "data": {
                                "sku": "SKU-XM-4P", "final_price_vnd": 5490000, "freeship": True}})),
                ToolMessage(name="pricing_get_quote", tool_call_id="q2",
                            content=json.dumps({"ok": True, "data": {
                                "sku": "SKU-XM-FLT", "final_price_vnd": 590000, "freeship": False}})),
            ],
        }
        compat_text = (
            "Dạ, màng lọc thay thế hợp với Xiaomi Smart 4 Pro là màng lọc Xiaomi Smart 4, "
            "dùng chung cho cả bản 4 Lite và 4 Pro, giá hôm nay 590.000đ và shop đang còn hàng."
        )
        fixed, fixes = bind_prices(compat_text, state_compat)
        self.assertEqual(fixes, [])
        self.assertEqual(fixed, compat_text)

        # 2) Accessory price after "kèm màng lọc" when only the main machine was quoted this call:
        #    must NEVER overwrite 590.000đ with the machine's 2.990.000đ.
        state_unquoted_acc = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-XM-4L"}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1",
                            content=json.dumps({"ok": True, "data": {
                                "sku": "SKU-XM-4L", "final_price_vnd": 2990000, "freeship": True}})),
            ],
        }
        acc_text = "Em lên đơn Xiaomi Smart 4 Lite 2.990.000đ kèm màng lọc 590.000đ cho anh ngay."
        fixed2, fixes2 = bind_prices(acc_text, state_unquoted_acc)
        self.assertEqual(fixes2, [])
        self.assertEqual(fixed2, acc_text)

    def test_freeship_conflicts_catches_cod_confusion_and_clause_level_claims(self):
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-MB-MON"}},
                ]),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1",
                            content=json.dumps({"ok": True, "data": {
                                "sku": "SKU-MB-MON", "final_price_vnd": 490000, "freeship": False}})),
            ],
        }
        # 1) "miễn phí ship COD" falsely promises free shipping -> MUST be flagged.
        self.assertTrue(freeship_conflicts(
            "Giá 1.990.000đ, chưa có khuyến mãi gì thêm ngoài miễn phí ship COD.", state))
        # 2) False freeship in clause 1 + "phí thu hộ 0đ" in clause 2 -> MUST be flagged.
        self.assertTrue(freeship_conflicts(
            "Máy hâm sữa thuộc ngành mẹ & bé nên được miễn phí vận chuyển toàn quốc, phí thu hộ cũng 0đ.", state))
        # 3) Legitimate COD-fee waiver (no free shipping claim) -> NOT flagged.
        self.assertEqual(freeship_conflicts(
            "Đơn chưa đạt mức miễn phí ship nên phí giao 25.000đ, còn phí thu hộ COD thì 0đ.", state), [])

    def test_returning_variant_attrs_survive_brief_cap_and_drive_prefetch_and_checkout(self):
        from ecommerce_callcenter_agent.agent.prefetch import _priced_sku
        from ecommerce_callcenter_agent.agent.checkout import unstated_attributes

        # 1) Over 8 facts in profile (address, payment, promo_code, objection, blocker, ...)
        #    must NOT evict customer's size/color from Call Brief.
        full_profile = {
            "address": {"value": "15 Phạm Ngọc Thạch, Đống Đa, Hà Nội", "source_kind": "customer_utterance"},
            "blocker": {"value": "so_sanh_gia", "source_kind": "customer_utterance"},
            "color": {"value": "xam", "source_kind": "customer_utterance"},
            "delivery_area": {"value": {"province": "Hà Nội", "district": "Đống Đa"}, "source_kind": "customer_utterance"},
            "objection": {"value": "so_sanh_gia", "source_kind": "customer_utterance"},
            "payment": {"value": "COD", "source_kind": "customer_utterance"},
            "product_advised": {"value": "SKU-SN-RUN2", "source_kind": "tool_result"},
            "product_interest": {"value": "SKU-SN-RUN2", "source_kind": "customer_utterance"},
            "promo_code": {"value": "RUN-10", "source_kind": "tool_result"},
            "size": {"value": "43", "source_kind": "customer_utterance"},
            "variant_sku": {"value": "SKU-SN-RUN2-43-XAM", "source_kind": "tool_result"},
        }
        state = {
            "identity": {"status": "resolved", "customer_ref": "C020"},
            "perception": {"intent": "ask_price", "entities": []},
            "retrieval_context": {
                "profile": {"data": full_profile, "must_not_ask": [], "stale_warnings": [], "open_questions": []},
                "episodic": {"items": [{"session_id": "s1", "date": "2026-10-16", "summary": "Hỏi RunLite 2 Pro"}]},
                "commerce": {"quotes_history": [], "orders": [], "journeys": []},
            },
            "messages": [HumanMessage(content="Alo em, hôm trước anh hỏi RunLite 2 Pro, giảm thêm được không?")],
        }
        brief = compact_call_brief(state)
        self.assertIn("size", brief["profile_facts"])
        self.assertIn("color", brief["profile_facts"])
        state["call_brief"] = brief

        # 2) Prefetch resolves exact variant SKU (so size-43 exclusion & surcharge are priced on Turn 1).
        self.assertEqual(_priced_sku(state, "SKU-SN-RUN2"), "SKU-SN-RUN2-43-XAM")
        # 3) unstated_attributes sees remembered size/color -> never blocks with variant_not_chosen.
        self.assertEqual(unstated_attributes(state, "SKU-SN-RUN2-43-XAM"), [])
        # 4) Even if brief were manually truncated without size, retrieval_context fallback still finds it.
        state_trunc = {**state, "call_brief": {**brief, "profile_facts": {k: v for k, v in brief["profile_facts"].items() if k != "size"}}}
        self.assertEqual(unstated_attributes(state_trunc, "SKU-SN-RUN2-43-XAM"), [])

    def test_stated_delivery_address_strips_question_and_payment_tails_and_preserves_city(self):
        cases = [
            (["Máy này giao về Lê Chân, Hải Phòng có mất phí không em?"], None),
            (["Cho chị hỏi giao tới Bình Thạnh có tính phí không em?"], None),
            (["Cô gọi tiếp đơn hôm trước, giao về mười hai Ngô Quyền, trả khi nhận hàng."], "12 Ngô Quyền"),
            (
                ["Chị ghi lại giao về Cần Thơ khoảng 2–3 ngày làm việc. Phí giao tới 44 Nguyễn Văn Cừ, Ninh Kiều là bao nhiêu vậy?"],
                "44 Nguyễn Văn Cừ, Ninh Kiều, Cần Thơ",
            ),
            # Dates after "giao tới" are delivery dates, NEVER delivery addresses.
            (["Nếu chị tạo đơn hôm nay mà hẹn giao tới 2026-10-23 thì vẫn được tặng màng lọc không em?"], None),
            (["Nếu tạo đơn hôm nay mà hẹn giao tới ngày 23/10 thì có được tặng quà không?"], None),
        ]
        for msgs, expected in cases:
            st = {"messages": [HumanMessage(content=m) for m in msgs]}
            self.assertEqual(stated_delivery_address(st), expected, msgs)

    def test_focus_disambiguates_returning_product_by_promo_or_recalled_price(self):
        from ecommerce_callcenter_agent.agent.checkout import checkout_view

        base_brief = {
            "is_returning": True,
            "profile_facts": {
                "product_advised": {"value": "SKU-SN-CAS", "source_kind": "tool_result"},
                "size": {"value": "43", "source_kind": "customer_utterance"},
            },
            "products_advised": [
                {"sku": "SKU-SN-CAS-43-DEN", "price_quoted_vnd": 940000, "quoted_on": "2026-10-22"},
                {"sku": "SKU-SN-RUN1-43-DEN", "price_quoted_vnd": 1340000, "quoted_on": "2026-10-22"},
            ],
        }
        # 1) Promo-code clue ("mã RUN mười") targets RUN1, NOT CAS.
        st_promo = {
            "turn_id": "call_2-t1",
            "identity": {"status": "resolved"},
            "call_brief": base_brief,
            "messages": [HumanMessage(
                content="Dạ, anh hỏi lại đôi em tư vấn hôm trước size 43: mã RUN mười còn áp dụng không?",
                additional_kwargs={"turn_id": "call_2-t1"},
            )],
        }
        self.assertEqual(checkout_view(st_promo)["focus"]["parent_sku"], "SKU-SN-RUN1")

        # 2) Recalled total COD (1.365.000 = 1.340.000 + 25.000 ship) targets RUN1, NOT CAS.
        st_price = {
            "turn_id": "call_2-t2",
            "identity": {"status": "resolved"},
            "call_brief": base_brief,
            "messages": [HumanMessage(
                content="Hôm qua em báo tổng COD về chỗ cũ là một triệu ba trăm sáu mươi lăm nghìn, hôm nay vẫn vậy chứ?",
                additional_kwargs={"turn_id": "call_2-t2"},
            )],
        }
        self.assertEqual(checkout_view(st_price)["focus"]["parent_sku"], "SKU-SN-RUN1")

        # 3) Competitor price mention must NOT switch product.
        st_comp = {
            "turn_id": "call_2-t1",
            "identity": {"status": "resolved"},
            "call_brief": base_brief,
            "messages": [HumanMessage(
                content="Bên kia anh thấy bán 1.340.000đ rẻ hơn, bên em giảm thêm không?",
                additional_kwargs={"turn_id": "call_2-t1"},
            )],
        }
        self.assertEqual(checkout_view(st_comp)["focus"]["parent_sku"], "SKU-SN-CAS")

    def test_focus_respects_later_customer_pivot_over_stale_alternative_focus(self):
        from ecommerce_callcenter_agent.agent.checkout import checkout_view

        st = {
            "turn_id": "call_1-t8",
            "identity": {"status": "resolved"},
            "product_focus": {"sku": "SKU-SN-CAS", "recommended": "SKU-SN-CAS", "turn_id": "call_1-t6"},
            "messages": [
                HumanMessage(content="Có mẫu nào rẻ hơn RunLite 1 không?", additional_kwargs={"turn_id": "call_1-t6"}),
                HumanMessage(content="Anh đang cần giày chạy bộ chuyên dụng. Có mẫu nào chạy bộ mềm hơn RunLite 1 không?", additional_kwargs={"turn_id": "call_1-t7"}),
                HumanMessage(content="Thôi để anh cân nhắc thêm đã.", additional_kwargs={"turn_id": "call_1-t8"}),
            ],
        }
        self.assertEqual(checkout_view(st)["focus"]["parent_sku"], "SKU-SN-RUN1")

    def test_prefetch_reuses_customer_size_across_compared_shoe_models(self):
        from ecommerce_callcenter_agent.agent.prefetch import _priced_sku

        st = {
            "turn_id": "call_1-t5",
            "perception": {"entities": [
                {"name": "size", "value": "43", "source_turn_id": "call_1-t1"},
            ]},
            "working_slots": {
                "product:SKU-SN-RUN1/size": {"scope": "product:SKU-SN-RUN1", "name": "size", "value": "43"},
            },
        }
        # Customer previously stated size 43 on RunLite 1, now asks about RunLite 2 Pro:
        # prefetch must price a size-43 variant (1.740.000), never the parent SKU (1.521.000).
        priced = _priced_sku(st, "SKU-SN-RUN2")
        self.assertIn("-43-", priced)

    def test_verifier_skips_respectively_parallel_comparison_sentences(self):
        from ecommerce_callcenter_agent.agent.verifier import bind_prices, misattributed_prices

        st = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-PRO"}},
                    {"id": "2", "name": "pricing_get_quote", "args": {"sku": "SKU-SS-AX40"}},
                ]),
                ToolMessage(tool_call_id="1", content=json.dumps({"ok": True, "data": {
                    "sku": "SKU-AP-PRO", "list_price_vnd": 7990000, "final_price_vnd": 7690000,
                }})),
                ToolMessage(tool_call_id="2", content=json.dumps({"ok": True, "data": {
                    "sku": "SKU-SS-AX40", "list_price_vnd": 6490000, "final_price_vnd": 6490000,
                }})),
            ]
        }
        reply = "Cả AirPure Pro và Samsung AX40 đều hợp phòng 35m², giá lần lượt là 7.690.000đ và 6.490.000đ."
        self.assertEqual(misattributed_prices(reply, st), [])
        fixed, edits = bind_prices(reply, st)
        self.assertEqual(fixed, reply)
        self.assertEqual(edits, [])

    def test_retracted_skus_never_collides_with_chay_bo_loai_nao_or_tui_tru(self):
        from ecommerce_callcenter_agent.agent.checkout import retracted_skus

        st_safe = {
            "messages": [
                HumanMessage(content="Anh đang cần giày chạy bộ RunLite 1 chuyên dụng, loại nào mềm hơn?"),
                HumanMessage(content="Màng lọc loại nào tương thích với máy lọc không khí AirPure X?"),
                HumanMessage(content="Chị muốn mua bộ lõi lọc thay thế và túi trữ sữa."),
            ]
        }
        self.assertEqual(retracted_skus(st_safe), set())

        st_drop = {
            "call_brief": {"products_advised": [
                {"sku": "SKU-MB-PUMP2"}, {"sku": "SKU-MB-STR2"}, {"sku": "SKU-MB-STER"},
            ]},
            "messages": [HumanMessage(content="Anh chốt 3 món đó nha, còn xe đẩy thì bỏ đi.")],
        }
        self.assertEqual(retracted_skus(st_drop), {"SKU-MB-STR2"})

    def test_handoff_recognizes_order_check_department_and_elder_pronouns(self):
        from ecommerce_callcenter_agent.perception.handoff_intent import read_handoff

        r1 = read_handoff("Cháu chuyển cô qua bộ phận kiểm tra đơn được không?", "Dạ cô, số dùng chung nên em chưa tra được.")
        self.assertEqual(r1.asks_person, "strong")
        r2 = read_handoff("Chuyển giúp cô tư vấn thêm nha.", "")
        self.assertEqual(r2.asks_person, "strong")
        r3 = read_handoff("Chuyển giúp chú qua bộ phận đơn hàng nhé.", "")
        self.assertEqual(r3.asks_person, "strong")

    def test_pb06_detects_child_goods_from_product_interest_and_orders_on_returning_call(self):
        from ecommerce_callcenter_agent.agent.handoff_rules import child_goods_in_discussion, handoff_verdict
        from ecommerce_callcenter_agent.perception.intent import read as read_intent

        msg = "Chào em, hôm qua chị nhờ kiểm tra cái máy em tư vấn có chứng nhận BPA-free cho những vật liệu nào tiếp xúc với sữa. Bên mình có thông tin xác minh chưa em?"
        reading = read_intent("", msg)

        # 1) Returning call where call_1 transferred immediately (only product_interest saved, no product_advised).
        st_interest = {
            "turn_id": "call_2-t1",
            "messages": [HumanMessage(content=msg, additional_kwargs={"turn_id": "call_2-t1"})],
            "intents": {"call_2-t1": reading},
            "call_brief": {
                "is_returning": True,
                "profile_facts": {"product_interest": {"value": "SKU-MB-PUMP1", "status": "usable"}},
                "current_interest": [],
                "products_advised": [],
            },
        }
        self.assertTrue(child_goods_in_discussion(st_interest))
        verdict = handoff_verdict(st_interest)
        self.assertEqual(verdict["verdict"], "required")
        self.assertIn("safety_PB06", verdict["reasons"])

        # 2) Returning call where baby product is only in prior orders.
        st_order = {
            "turn_id": "call_2-t1",
            "messages": [HumanMessage(content=msg, additional_kwargs={"turn_id": "call_2-t1"})],
            "intents": {"call_2-t1": reading},
            "call_brief": {
                "is_returning": True,
                "profile_facts": {},
                "orders": [{"order_id": "OD1", "sku": "SKU-MB-STR2"}],
            },
        }
        self.assertTrue(child_goods_in_discussion(st_order))
        self.assertEqual(handoff_verdict(st_order)["verdict"], "required")

        # 3) Non-baby product (air purifier) must NOT be falsely escalated as required PB-06.
        st_non_baby = {
            "turn_id": "call_2-t1",
            "messages": [HumanMessage(content="Vỏ nhựa máy hôm trước có BPA không em?", additional_kwargs={"turn_id": "call_2-t1"})],
            "intents": {"call_2-t1": read_intent("", "Vỏ nhựa máy hôm trước có BPA không em?")},
            "call_brief": {
                "is_returning": True,
                "profile_facts": {"product_interest": {"value": "SKU-AP-X", "status": "usable"}},
            },
        }
        self.assertFalse(child_goods_in_discussion(st_non_baby))
        self.assertNotEqual(handoff_verdict(st_non_baby)["verdict"], "required")

    def test_order_invariants_block_out_of_stock_and_cod_over_limit_for_host_and_model(self):
        from unittest import mock
        from ecommerce_callcenter_agent.agent.checkout import checkout_projection, checkout_view, order_refusal
        from ecommerce_callcenter_agent.agent.nodes.orchestrator import _host_order
        from ecommerce_callcenter_agent.perception.intent import read as read_intent

        go_ahead = "Ông xã chị đồng ý rồi, lấy luôn xe đẩy Joie Pact nha, giao về 5 Nguyễn Huệ, Quy Nhơn, trả tiền khi nhận."
        base = {
            "turn_id": "t1", "call_date": "2026-10-27",
            "identity": {"status": "resolved", "customer_ref": "C1"},
            "intents": {"t1": read_intent("", go_ahead)},
            "perception": {"entities": []},
            "working_slots": {}, "cart": [],
            "orchestration": {"tool_outcomes": []},
            "call_brief": {"products_advised": [{"sku": "SKU-MB-STR1", "price_quoted_vnd": 3490000}]},
            "messages": [
                HumanMessage(content=go_ahead, additional_kwargs={"turn_id": "t1"}),
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-MB-STR1"}},
                    {"id": "i1", "name": "inventory_check", "args": {"sku": "SKU-MB-STR1"}},
                ], additional_kwargs={"turn_id": "t1"}),
                ToolMessage(name="pricing_get_quote", tool_call_id="q1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-MB-STR1", "final_price_vnd": 3490000, "applied_promos": []},
                })),
                ToolMessage(name="inventory_check", tool_call_id="i1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-MB-STR1", "in_stock": False, "qty": 0},
                })),
            ],
        }
        ctx = mock.Mock(final_continuation=False, crm_client=object())
        self.assertEqual(checkout_view(base)["status"], "out_of_stock")
        self.assertIs(checkout_projection(base).get("in_stock"), False)
        self.assertIsNone(_host_order(base, ctx))
        self.assertEqual(order_refusal(base, {"sku": "SKU-MB-STR1", "qty": 1, "price_vnd": 3490000}), "out_of_stock")

        # Insufficient exact stock for multi-unit order (avail=1, requested=2) is also blocked.
        low_stock = {
            **base,
            "messages": [
                *base["messages"][:-1],
                ToolMessage(name="inventory_check", tool_call_id="i1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-MB-STR1", "in_stock": True, "qty": 1},
                })),
            ],
        }
        self.assertEqual(
            order_refusal(low_stock, {"lines": [{"sku": "SKU-MB-STR1", "qty": 2, "price_vnd": 3490000}]}),
            "out_of_stock",
        )
        self.assertIsNone(order_refusal(low_stock, {"sku": "SKU-MB-STR1", "qty": 1, "price_vnd": 3490000}))

        # COD > 10,000,000 VND is blocked for COD, allowed for bank transfer.
        high_cod = {
            **base,
            "messages": [
                *base["messages"][:-1],
                ToolMessage(name="inventory_check", tool_call_id="i1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-BDL-AIR", "in_stock": True, "qty": 6},
                })),
            ],
        }
        self.assertEqual(
            order_refusal(high_cod, {
                "lines": [{"sku": "SKU-BDL-AIR", "qty": 2, "price_vnd": 6390000}],
                "payment": "COD",
            }),
            "cod_over_limit",
        )
        self.assertIsNone(
            order_refusal(high_cod, {
                "lines": [{"sku": "SKU-BDL-AIR", "qty": 2, "price_vnd": 6390000}],
                "payment": "bank",
            }),
        )

    def test_catalog_aware_order_qty_rejects_combo_pack_spec_numbers_and_allows_real_qty(self):
        from ecommerce_callcenter_agent.perception.fallback import fallback_entities
        from ecommerce_callcenter_agent.perception.numbers import order_quantity_supported

        # Embedded combo/pack/spec/model/address/stock numbers MUST be rejected as order qty,
        # even when the LLM quotes only a narrow substring as source_text.
        reject_cases = [
            (2, "2 màng lọc", "Alo em, hôm trước anh hỏi combo AirPure Y kèm 2 màng lọc; giảm thêm được không?"),
            (2, "combo AirPure Y kèm 2 màng lọc", "Alo em, combo AirPure Y kèm 2 màng lọc giá bao nhiêu?"),
            (50, "50 túi trữ sữa", "Combo Spectra S1 + máy hâm sữa Fatz + 50 túi trữ sữa giá sao em?"),
            (50, "50 túi", "Túi trữ sữa Sunmum 50 túi còn hàng không em?"),
            (3, "3 đôi", "Tất thể thao RunLite (3 đôi) có màu trắng không?"),
            (3, "3 đôi", "Anh xem tất thể thao RunLite 3 đôi nha"),
            (9, "9 lõi", "Máy lọc nước RO Karofi 9 lõi giá bao nhiêu?"),
            (10, "10 lõi", "Kangaroo 10 lõi bảo hành mấy tháng?"),
            (4, "4 chức năng", "Máy hâm sữa Fatz 4 chức năng có sẵn không?"),
            (2, "2 chiều", "Xe đẩy 2 chiều Combi Sugocal nặng mấy kg?"),
            (4, "4 Lite", "Xiaomi Smart 4 Lite giá hôm nay sao?"),
            (2, "2 Pro", "Giày RunLite 2 Pro size 39 còn không?"),
            (44, "44 Lê Lợi", "Lên đơn giao 44 Lê Lợi, phường Thạch Thang, Hải Châu, Đà Nẵng"),
            (7, "quận 7", "Giao về quận 7, TP.HCM nhé"),
            (3, "còn 3 cái", "Bên shop còn 3 cái không em?"),
        ]
        for val, src, full in reject_cases:
            with self.subTest(val=val, src=src):
                self.assertFalse(order_quantity_supported(val, src, [full]))

        # Genuine customer order quantities MUST stay accepted.
        accept_cases = [
            (2, "2 combo", "Anh mua 2 combo AirPure Y kèm 2 màng lọc nhé"),
            (2, "2 màng lọc", "Anh mua 2 màng lọc thay thế AirPure nhé"),
            (3, "3 đôi", "Chốt cho anh 3 đôi tất thể thao nha"),
            (2, "2 máy", "Chị lấy 2 máy lọc không khí AirPure Y"),
            (3, "3 bộ", "Cho anh đặt 3 bộ giao về Đà Nẵng"),
            (2, "2 cái", "2 cái"),
        ]
        for val, src, full in accept_cases:
            with self.subTest(val=val, src=src):
                self.assertTrue(order_quantity_supported(val, src, [full]))

        # Fallback deterministic extractor also respects order-qty guards.
        self.assertNotIn("qty", {e.name for e in fallback_entities("kèm 2 bộ màng lọc dự phòng", "t1", "2026-10-21")})
        self.assertNotIn("qty", {e.name for e in fallback_entities("còn 3 cái không em", "t1", "2026-10-21")})
        self.assertEqual(
            next((e.value for e in fallback_entities("chốt cho anh 2 bộ nha", "t1", "2026-10-21") if e.name == "qty"), None),
            2,
        )

    def test_prefetch_focus_aligns_with_catalog_combo_mentions_and_address_splits_semicolon(self):
        from ecommerce_callcenter_agent.agent.prefetch import _focus_sku

        # Unambiguous combo mention wins over narrower perception SKU ("SKU-AP-Y") in prefetch.
        st = {
            "turn_id": "t1", "stage": "S3", "call_date": "2026-10-21",
            "messages": [HumanMessage(
                content="Alo em, hôm trước anh hỏi combo AirPure Y kèm 2 màng lọc; giảm thêm được không?",
                additional_kwargs={"turn_id": "t1"},
            )],
            "perception": {"entities": [
                {"name": "sku", "value": "SKU-AP-Y", "source_turn_id": "t1", "source_text": "AirPure Y"},
            ]},
            "cart": [], "working_slots": {}, "call_brief": {}, "orchestration": {"tool_outcomes": []},
        }
        self.assertEqual(_focus_sku(st), "SKU-BDL-AIR")

        # Address stops at semicolon & dash-separated payment tails, preserving hyphenated provinces.
        st_semi = {
            "messages": [HumanMessage(
                content="Ừ, vậy anh lấy combo, lên đơn giao 44 Lê Lợi, phường Thạch Thang, Hải Châu, Đà Nẵng; anh trả tiền khi nhận.",
                additional_kwargs={"turn_id": "t2"},
            )],
        }
        self.assertEqual(stated_delivery_address(st_semi), "44 Lê Lợi, phường Thạch Thang, Hải Châu, Đà Nẵng")

        st_dash = {
            "messages": [HumanMessage(
                content="Giao về 44 Lê Lợi, Đà Nẵng - anh trả COD nhé.",
                additional_kwargs={"turn_id": "t2"},
            )],
        }
        self.assertEqual(stated_delivery_address(st_dash), "44 Lê Lợi, Đà Nẵng")

        st_hyphen_place = {
            "messages": [HumanMessage(
                content="Giao về 12 Thùy Vân, Bà Rịa - Vũng Tàu nhé em.",
                additional_kwargs={"turn_id": "t2"},
            )],
        }
        self.assertEqual(stated_delivery_address(st_hyphen_place), "12 Thùy Vân, Bà Rịa - Vũng Tàu")

    def test_callback_time_window_exposes_window_start_without_breaking_ambiguous_hours(self):
        from ecommerce_callcenter_agent.agent.nodes.tool import _callback_wanted
        from ecommerce_callcenter_agent.agent.request import customer_time
        from ecommerce_callcenter_agent.perception.datetimes import Ambiguous, callback_slot

        slot = callback_slot("Chiều nay khoảng 3 tới 5 giờ chị tiện nghe máy nha em.", "2026-10-16")
        self.assertIsInstance(slot, Ambiguous)
        self.assertEqual(slot.reason, "time_window")
        self.assertEqual(slot.candidates, ("2026-10-16T15:00", "2026-10-16T17:00"))

        st = {
            "turn_id": "t5", "call_date": "2026-10-16",
            "messages": [AIMessage(content="Chị tiện giờ nào để em gọi lại ạ?"), HumanMessage(
                content="Chiều nay khoảng 3 tới 5 giờ chị tiện nghe máy nha em.",
                additional_kwargs={"turn_id": "t5"},
            )],
            "intents": {},
        }
        self.assertEqual(
            customer_time(st),
            {"window": ["2026-10-16T15:00", "2026-10-16T17:00"], "start": "2026-10-16T15:00"},
        )
        self.assertTrue(_callback_wanted(st))

        # A bare hour follows the 24-hour clock. Two named hours still need clarification.
        st_amb = {
            "turn_id": "t5", "call_date": "2026-10-16",
            "messages": [HumanMessage(content="8h mai gọi anh nhé", additional_kwargs={"turn_id": "t5"})],
        }
        self.assertEqual(
            customer_time(st_amb),
            {"at": "2026-10-17T08:00"},
        )
        st_amb["messages"][0].content = "08:00 hoặc 20:00 mai gọi anh nhé"
        self.assertEqual(
            customer_time(st_amb),
            {"candidates": ["2026-10-17T08:00", "2026-10-17T20:00"]},
        )

    def test_bind_prices_fixes_list_price_misstated_as_current_discounted_price(self):
        state = {
            "messages": [
                AIMessage(content="", tool_calls=[
                    {"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-PRO"}},
                ]),
                ToolMessage(
                    name="pricing_get_quote",
                    tool_call_id="q1",
                    content=json.dumps({
                        "ok": True,
                        "data": {"sku": "SKU-AP-PRO", "list_price_vnd": 7990000, "final_price_vnd": 6791500},
                    }),
                ),
            ],
        }
        # Misstating list price after "giờ còn" (even in a sentence mentioning "hôm trước") -> bound to final price.
        bad = "Dạ máy AirPure Pro chị xem hôm trước giờ còn 7.990.000đ ạ."
        fixed, fixes = bind_prices(bad, state)
        self.assertEqual(fixes, [(7990000, 6791500)])
        self.assertIn("giờ còn 6.791.500đ", fixed)

        # Negative controls: explicit list price and earlier-quote recall MUST stay untouched.
        ok_list = "Hôm nay AirPure Pro giá gốc 7.990.000đ, giờ còn 6.791.500đ ạ."
        unchanged_list, fixes_list = bind_prices(ok_list, state)
        self.assertEqual(fixes_list, [])
        self.assertEqual(unchanged_list, ok_list)

        ok_prev = "Hôm qua em báo chị 7.990.000đ, nay áp mã 11-11 còn 6.791.500đ ạ."
        unchanged_prev, fixes_prev = bind_prices(ok_prev, state)
        self.assertEqual(fixes_prev, [])
        self.assertEqual(unchanged_prev, ok_prev)

    def test_speech_rules_243_general_extractions_and_negative_controls(self):
        # 1) Multi-unit total phrased after the amount ("cho cả ba máy") -> total_vnd, not price_vnd.
        c_total = extract_claims("Dạ, ba máy AirPure X giá hôm nay là 12.225.000đ cho cả ba máy ạ.")
        self.assertTrue(any(c["field"] == "total_vnd" and c["value"] == 12225000 for c in c_total))
        self.assertFalse(any(c["field"] == "price_vnd" and c["value"] == 12225000 for c in c_total))

        # 2) Itemized "sau khuyến mãi và <Product B> <price>" -> Product B gets price_vnd, not promo_discount_vnd.
        c_pair = extract_claims(
            "Tổng hai máy là 13.680.000đ, trong đó AirPure Pro còn 7.690.000đ sau khuyến mãi và Karofi 9 lõi 5.990.000đ."
        )
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 5990000 and c.get("sku") == "SKU-WF-RO9" for c in c_pair))
        self.assertFalse(any(c["field"] == "promo_discount_vnd" and c["value"] == 5990000 for c in c_pair))

        # 3) Comparative modifier ("A rẻ hơn B nhiều, ... giá X") keeps subject A, not B.
        c_cmp = extract_claims("Dạ mẫu Giày sneaker Urban Classic rẻ hơn RunLite 1 nhiều, size 43 màu đen giá 940.000đ ạ.")
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 940000 and c.get("sku") == "SKU-SN-CAS" for c in c_cmp))

        # 4) Refusal to extend an expired gift promo -> active=False (not True).
        c_exp = extract_claims(
            "Dạ không được anh ạ, mã PUMP-GIFT tặng túi trữ sữa chỉ áp dụng đến hết 13/10 nên hôm nay em không thể gia hạn hay tặng bù ngoại lệ được."
        )
        self.assertTrue(any(c["field"] == "promo_PUMP-GIFT_active" and c["value"] is False for c in c_exp))
        self.assertFalse(any(c["field"] == "promo_PUMP-GIFT_active" and c["value"] is True for c in c_exp))

        # 5) "không có ưu đãi thay thế" does not flip active promo to False, while "không có khuyến mãi" still does.
        c_no_alt = extract_claims("Hiện không có ưu đãi thay thế nào cho quà tặng này ạ.")
        self.assertFalse(any(c["field"] in {"promo_active", "promo_gift_active"} and c["value"] is False for c in c_no_alt))
        c_no_promo = extract_claims("Hiện mẫu này không có khuyến mãi nào ạ.")
        self.assertTrue(any(c["field"] == "promo_active" and c["value"] is False for c in c_no_promo))

        # 6) Quoted fallback main_product & unsolicited "em gợi ý" alternative do not hijack main_sku.
        rows_list = [
            {"turn": 1, "customer_text": "Giá RunLite 1 hôm nay bao nhiêu?",
             "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-SN-RUN1"}, "result": {"sku": "SKU-SN-RUN1"}}],
             "claims": extract_claims("Hôm trước em báo RunLite 1 giá 1.161.000đ ạ.")},
            {"turn": 2, "customer_text": "Có mẫu nào form rộng hơn không?", "tool_calls": [],
             "claims": extract_claims("Bên em có mẫu HikePro form rộng, giá niêm yết 1.990.000đ ạ.")},
        ]
        bind_call_claims(rows_list)
        self.assertTrue(any(c["field"] == "alt_list_price_vnd" and c["value"] == 1990000 for c in rows_list[1]["claims"]))

        rows_sug = [
            {"turn": 1, "customer_text": "Giá AirPure X hôm nay sao em?",
             "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X"}, "result": {"sku": "SKU-AP-X"}}],
             "claims": extract_claims("Dạ AirPure X hôm nay giá 4.890.000đ ạ.")},
            {"turn": 2, "customer_text": "Còn giảm thêm không?",
             "tool_calls": [{"name": "pricing.get_quote", "args": {"sku": "SKU-XM-4L"}, "result": {"sku": "SKU-XM-4L"}}],
             "claims": extract_claims("Nếu chị muốn trong ngân sách, em gợi ý máy Xiaomi Smart 4 Lite giá 2.990.000đ.")},
        ]
        bind_call_claims(rows_sug)
        self.assertTrue(any(c["field"] == "price_vnd" and c["value"] == 4890000 for c in rows_sug[0]["claims"]))
        self.assertTrue(any(c["field"] == "alt_price_vnd" and c["value"] == 2990000 for c in rows_sug[1]["claims"]))

    def test_payment_consent_and_discontinued_successor_disambiguation(self):
        from ecommerce_callcenter_agent.agent.basket import payment_in
        from ecommerce_callcenter_agent.agent.checkout import consent_refusal

        # 1) Filler-tolerant payment_in + negative controls.
        for phrase, expected in (
            ("Thu tiền COD khi nhận hàng nhé.", "COD"),
            ("Giao về 45 Tây Sơn, Đống Đa giúp anh, thu hộ COD nhé.", "COD"),
            ("Ship về số 284 Cần Thơ thu hộ 7.280.000đ nhé.", "COD"),
            ("Minh chuyển khoản trước toàn bộ giá trị đơn nhé.", "bank"),
            ("Thanh toán chuyển khoản VietQR giúp mình nhé.", "bank"),
            ("Mã COD-0 là phí thu hộ COD 0đ ạ.", None),
            ("Phí thu hộ 0đ ạ.", None),
            ("Shop không thu tiền COD với đơn này ạ.", None),
            ("Trả COD hay chuyển khoản cũng được hả em?", None),
        ):
            with self.subTest(payment_phrase=phrase):
                self.assertEqual(payment_in(phrase), expected)

        # Agent-assumed payment in earlier turn can be overridden by customer's explicit payment.
        xm_args = {"sku": "SKU-AF-XM", "qty": 1, "price_vnd": 1_590_000, "payment": "bank",
                   "address": "40 Hùng Vương, Tam Kỳ, Quảng Nam"}
        xm_msgs = [
            HumanMessage(content="Lên đơn nồi Xiaomi 4.5L cho Minh.", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "qx", "name": "pricing_get_quote", "args": {"sku": "SKU-AF-XM"}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(tool_call_id="qx", content=json.dumps({
                "ok": True, "data": {"sku": "SKU-AF-XM", "final_price_vnd": 1_590_000, "applied_promos": []},
            })),
            AIMessage(content="Mình xác nhận chốt một nồi Xiaomi 4.5L giá 1.590.000đ, thanh toán khi nhận hàng đúng không ạ?",
                      additional_kwargs={"turn_id": "t1"}),
            HumanMessage(content="Đóng gói gửi về số 40 Hùng Vương, Tam Kỳ, Quảng Nam. Minh chuyển khoản trước toàn bộ nhé.",
                         additional_kwargs={"turn_id": "t2"}),
        ]
        self.assertIsNone(consent_refusal({"turn_id": "t2", "messages": xm_msgs}, args=xm_args))
        self.assertEqual(consent_refusal({"turn_id": "t2", "messages": xm_msgs}, args={**xm_args, "payment": "COD"}),
                         "customer_confirmation_required")

        # 2) Receiving-at-location + "thu tiền COD" after checkout offer + open extra-info question.
        addr = "62 phường Thuận Giao, Thuận An, Bình Dương"
        args_pro = {"sku": "SKU-AP-PRO", "qty": 1, "price_vnd": 7_690_000, "payment": "COD", "address": addr}
        base_msgs = [
            HumanMessage(content="Báo giá AirPure Pro giúp mình.", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "q1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-PRO"}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(tool_call_id="q1", content=json.dumps({
                "ok": True, "data": {"sku": "SKU-AP-PRO", "final_price_vnd": 7_690_000, "applied_promos": []},
            })),
            AIMessage(content="Dạ AirPure Pro hôm nay 7.690.000đ. Mình muốn em lên đơn luôn hay cần thêm thông tin gì trước ạ?",
                      additional_kwargs={"turn_id": "t1"}),
        ]
        ok_receive = {"turn_id": "t2", "messages": [*base_msgs, HumanMessage(
            content=f"Nhận tại số {addr} nha em. Thu tiền COD khi nhận hàng nhé.",
            additional_kwargs={"turn_id": "t2"},
        )]}
        self.assertIsNone(consent_refusal(ok_receive, args=args_pro))
        hold_receive = {"turn_id": "t2", "messages": [*base_msgs, HumanMessage(
            content=f"Khoan em, nhận tại số {addr} thu tiền COD nhé.",
            additional_kwargs={"turn_id": "t2"},
        )]}
        self.assertEqual(consent_refusal(hold_receive, args=args_pro), "customer_confirmation_required")

        # 3) Multi-item offer without spoken total: customer confirms address, COD, and exact live unit price.
        pair_lines = [
            {"sku": "SKU-AP-X", "qty": 1, "price_vnd": 4_890_000},
            {"sku": "SKU-AP-MINI", "qty": 1, "price_vnd": 1_095_000},
        ]
        pair_msgs = [
            HumanMessage(content="Lấy cặp AirPure X và AirPure Mini hôm nay.", additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "q2", "name": "pricing_quote_order", "args": {"lines": pair_lines}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(tool_call_id="q2", content=json.dumps({
                "ok": True,
                "data": {
                    "total_vnd": 5_985_000,
                    "units": [
                        {"sku": "SKU-AP-X", "final_price_vnd": 4_890_000},
                        {"sku": "SKU-AP-MINI", "final_price_vnd": 1_095_000},
                    ],
                },
            })),
            AIMessage(content="Dạ cặp này rất hợp nhà mình. Mình chốt đơn này luôn nhé, cho em xin địa chỉ giao hàng.",
                      additional_kwargs={"turn_id": "t1"}),
        ]
        pair_args = {"lines": pair_lines, "payment": "COD", "address": "200 Trảng Dài, Biên Hòa, Đồng Nai"}
        ok_pair = {"turn_id": "t2", "messages": [*pair_msgs, HumanMessage(
            content="Áp mã AIR-2ND-50 cho AirPure Mini thành 1.095.000đ giúp Minh, thu tiền mặt tại số 200 Trảng Dài, Biên Hòa, Đồng Nai.",
            additional_kwargs={"turn_id": "t2"},
        )]}
        self.assertIsNone(consent_refusal(ok_pair, args=pair_args))
        wrong_price_pair = {"turn_id": "t2", "messages": [*pair_msgs, HumanMessage(
            content="Giảm AirPure Mini thành 900.000đ giúp Minh, thu tiền mặt tại số 200 Trảng Dài, Biên Hòa, Đồng Nai.",
            additional_kwargs={"turn_id": "t2"},
        )]}
        self.assertEqual(consent_refusal(wrong_price_pair, args=pair_args), "customer_confirmation_required")

        # 4) Returning customer unchanged prior quote with direct delivery + "thu hộ COD".
        ret_args = {"sku": "SKU-WF-RO10", "qty": 1, "price_vnd": 6_890_000, "payment": "COD", "address": "45 Tây Sơn, Đống Đa"}
        ret_msgs = [
            HumanMessage(content="Alo, anh Bách hôm trước xem máy đó đây, giao về 45 Tây Sơn, Đống Đa giúp anh, thu hộ COD nhé.",
                         additional_kwargs={"turn_id": "t1"}),
            AIMessage(content="", tool_calls=[{"id": "q3", "name": "pricing_get_quote", "args": {"sku": "SKU-WF-RO10"}}],
                      additional_kwargs={"turn_id": "t1"}),
            ToolMessage(tool_call_id="q3", content=json.dumps({
                "ok": True, "data": {"sku": "SKU-WF-RO10", "final_price_vnd": 6_890_000},
            })),
        ]
        ok_ret = {"turn_id": "t1", "call_brief": {
            "is_returning": True, "products_advised": [{"sku": "SKU-WF-RO10", "price_quoted_vnd": 6_890_000}],
        }, "messages": ret_msgs}
        self.assertIsNone(consent_refusal(ok_ret, args=ret_args))
        changed_ret = {"turn_id": "t1", "call_brief": {
            "is_returning": True, "products_advised": [{"sku": "SKU-WF-RO10", "price_quoted_vnd": 6_490_000}],
        }, "messages": ret_msgs}
        self.assertEqual(consent_refusal(changed_ret, args=ret_args), "customer_confirmation_required")

        # 5) Discontinued SKU vs successor SKU price disambiguation in bind_prices.
        disc_state = {
            "messages": [
                AIMessage(content="", tool_calls=[{"id": "d1", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X-2024"}}]),
                ToolMessage(tool_call_id="d1", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-AP-X-2024", "list_price_vnd": 4_290_000, "final_price_vnd": 4_290_000},
                })),
                AIMessage(content="", tool_calls=[{"id": "d2", "name": "pricing_get_quote", "args": {"sku": "SKU-AP-X"}}]),
                ToolMessage(tool_call_id="d2", content=json.dumps({
                    "ok": True, "data": {"sku": "SKU-AP-X", "list_price_vnd": 4_890_000, "final_price_vnd": 4_890_000},
                })),
            ],
        }
        swapped = "Dạ đúng rồi chị, bản 2024 ngừng bán từ 01/06/2026 và mẫu thay thế là AirPure X bản mới, giá hôm nay 4.290.000đ ạ."
        fixed_succ, fixes_succ = bind_prices(swapped, disc_state)
        self.assertEqual(fixes_succ, [(4_290_000, 4_890_000)])
        self.assertIn("4.890.000đ", fixed_succ)
        old_only = "Dạ bản AirPure X 2024 đã ngừng bán, trước đây giá 4.290.000đ ạ."
        self.assertEqual(bind_prices(old_only, disc_state), (old_only, []))


if __name__ == "__main__":
    unittest.main()
