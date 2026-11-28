"""The product remembered as advised, and ordered, is the one that fits the customer.

Regression for BTC SAMPLE-01 (2026-11-22 run): for a family with a small child the agent
advised AirPure Y (child lock) next to AirPure X (none), but memory kept X because only X
was priced by a tool that turn; the next call then ordered X on "lên đơn đi".
"""
from datetime import date
import json
from pathlib import Path
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.agent.checkout import _chosen_despite_unmet_need, order_refusal
from ecommerce_callcenter_agent.agent.memory import advised_candidates, quote_candidates
from ecommerce_callcenter_agent.agent.offers import drop_repeated_offer
from ecommerce_callcenter_agent.agent.prefetch import prefetch_plan
from ecommerce_callcenter_agent.memory.sources import TurnSource
from ecommerce_callcenter_agent.perception.fallback import fallback_entities

X, Y = "SKU-AP-X", "SKU-AP-Y"
RESOLVER = default_resolver()


def _item(sku: str) -> dict:
    product = RESOLVER.product(sku)
    return {"sku": sku, "name": product["name"], "category": product["category"],
            "list_price_vnd": product["list_price_vnd"],
            "attributes": product.get("attributes") or {}}


def _base_state(messages: list, **extra) -> dict:
    return {"session_id": "s", "turn_id": "turn-2", "call_date": "2026-10-15",
            "messages": messages, "perception": {"entities": []}, "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "call_brief": {"profile_facts": {"has_children": True, "room_area_m2": 25,
                                             "budget_vnd": 5_000_000}},
            **extra}


def _catalog_turn(skus=(X, Y)) -> list:
    """Turn 1 of the call: a catalog search that returned both machines."""
    return [
        HumanMessage(content="Chị muốn hỏi máy lọc không khí cho phòng 25 mét vuông.",
                     additional_kwargs={"turn_id": "turn-1"}),
        AIMessage(content="", tool_calls=[{"name": "catalog_search", "id": "c1",
                                           "args": {"query": "máy lọc không khí"}}],
                  additional_kwargs={"turn_id": "turn-1"}),
        ToolMessage(content=json.dumps({"ok": True, "data": {"items": [_item(sku) for sku in skus]}}),
                    tool_call_id="c1"),
    ]


class AdvisedProductMemoryTests(unittest.TestCase):
    def setUp(self):
        self.source = TurnSource("s", "turn-2", date(2026, 10, 15))
        self.x_price = RESOLVER.product(X)["list_price_vnd"]
        self.y_price = RESOLVER.product(Y)["list_price_vnd"]

    def state(self, reply: str) -> dict:
        messages = [*_catalog_turn(), HumanMessage(
            content="Nhà chị có bé nhỏ, ngân sách tầm 5 triệu thôi em.",
            additional_kwargs={"turn_id": "turn-2"})]
        return _base_state(messages, final_response=reply, tool_calls=[{
            "name": "pricing.get_quote", "id": "q1", "args": {"sku": X},
            "result": {"sku": X, "final_price_vnd": self.x_price, "applied_promos": []}}])

    def interests(self, candidates) -> list:
        return [c.value for c in candidates if c.target == "profile_fact"
                and c.canonical_key == "need.product_interest"]

    def advised(self, state) -> list:
        return [c.value for c in advised_candidates(state, self.source)]

    def test_the_machine_advised_from_an_earlier_lookup_is_remembered(self):
        reply = (f"Có bé nhỏ thì em khuyên chị AirPure Y, có khoá an toàn cho trẻ, giá "
                 f"{self.y_price:,}đ. Còn AirPure X giá {self.x_price:,}đ thì không có "
                 f"khoá an toàn ạ.").replace(",", ".")
        state = self.state(reply)
        # Both prices were read out: both are products the customer is interested in.
        candidates = quote_candidates(state, self.source)
        self.assertEqual(sorted(self.interests(candidates)), [X, Y])
        quoted = {c.payload["sku"] for c in candidates if c.target == "quote"}
        self.assertEqual(quoted, {X, Y})
        # The advice is Y, as the reading of the reply says, grounded in turn 1's search.
        state["product_focus"] = {"sku": Y, "recommended": Y, "alternatives": [X],
                                  "customer_chose": None, "turn_id": "turn-2"}
        self.assertEqual(self.advised(state), [Y])

    def test_the_alternative_alone_does_not_replace_the_advice(self):
        reply = f"AirPure X hôm nay giá {self.x_price:,}đ ạ.".replace(",", ".")
        state = self.state(reply)
        candidates = quote_candidates(state, self.source)
        self.assertEqual(self.interests(candidates), [X])
        self.assertEqual([c.payload["sku"] for c in candidates if c.target == "quote"], [X])
        # Without a reading of this reply nothing is written as advised: Y stays advised.
        self.assertEqual(self.advised(state), [])

    def test_offer_for_another_model_does_not_retarget_a_promotion_enquiry(self):
        state = self.state("AirPure X chưa có giảm thêm. Chị có thể tham khảo AirPure Y.")
        state["messages"][-1].content = "Mẫu đã tư vấn còn ưu đãi giảm giá nào nữa không em?"
        state["call_brief"]["profile_facts"]["product_advised"] = {"value": X}
        state["product_focus"] = {"sku": Y, "recommended": Y, "turn_id": "turn-2"}
        self.assertEqual(self.advised(state), [])
        state["messages"][-1].content = "Em gợi ý mẫu khác có khuyến mãi cho chị nhé."
        self.assertEqual(self.advised(state), [Y])
        state["messages"][-1].content = "Vậy chị chọn AirPure Y luôn."
        state["product_focus"]["customer_chose"] = Y
        self.assertEqual(self.advised(state), [Y])


class OrderNeedsAChoiceTests(unittest.TestCase):
    def state(self, question: str, answer: str) -> dict:
        return _base_state([
            HumanMessage(content="Ông xã chị đồng ý rồi, giá vẫn như hôm trước đúng không?"),
            AIMessage(content=question),
            HumanMessage(content=answer),
        ])

    def test_go_ahead_does_not_choose_a_machine_that_misses_a_need(self):
        state = self.state("Dạ giá AirPure X vẫn vậy, nhưng máy không có khoá an toàn cho bé. "
                           "Chị muốn em tìm mẫu khác có khoá an toàn không ạ?",
                           "Ừ em lên đơn cho chị đi.")
        self.assertFalse(_chosen_despite_unmet_need(state, X))
        self.assertEqual(order_refusal(state, {"sku": X}),
                         "product_misses_stated_need")

    def test_agreeing_to_a_question_naming_it_chooses_it(self):
        state = self.state("Dạ AirPure X không có khoá an toàn cho bé, chị vẫn lấy AirPure X ạ?",
                           "Ừ chị vẫn lấy.")
        self.assertTrue(_chosen_despite_unmet_need(state, X))
        state["messages"][-1].content = "Okie em."
        self.assertTrue(_chosen_despite_unmet_need(state, X))

    def test_naming_it_chooses_it(self):
        state = self.state("Chị lấy mẫu nào ạ?", "Chị lấy AirPure X.")
        self.assertTrue(_chosen_despite_unmet_need(state, X))

    def test_a_machine_meeting_every_need_needs_no_choice(self):
        state = self.state("Chị muốn em lên đơn không ạ?", "Ừ em lên đơn đi.")
        self.assertTrue(_chosen_despite_unmet_need(state, Y))
        self.assertIsNone(order_refusal(state, {"sku": Y}))

    def test_mismatched_product_does_not_get_a_purchase_invitation(self):
        state = _base_state([
            HumanMessage(content="AirPure X có khóa trẻ em không em?",
                         additional_kwargs={"turn_id": "turn-2"})])
        warning = "AirPure X không có khóa trẻ em ạ."
        offer = "Chị có muốn em đặt hàng AirPure X luôn không ạ?"
        self.assertEqual(drop_repeated_offer(f"{warning} {offer}", state), (warning, 1))


class NeedsChangePrefetchTests(unittest.TestCase):
    def test_btc_sample_reconsiders_the_earlier_recommendation_after_learning_about_children(self):
        path = Path(__file__).resolve().parents[1] / "dataset/btc/test_set/public_sample/SAMPLE-01.json"
        words = json.loads(path.read_text(encoding="utf-8"))["calls"]["call_1"]["customer_turns"][1]
        state = _base_state([
            *_catalog_turn(),
            AIMessage(content="Với phòng 25 mét vuông, em gợi ý AirPure X ạ.",
                      additional_kwargs={"turn_id": "turn-1"}),
            HumanMessage(content=words, additional_kwargs={"turn_id": "turn-2"}),
        ], stage="S3", product_focus={"sku": X, "recommended": X, "turn_id": "turn-1"},
            perception={"entities": [item.model_dump() for item in fallback_entities(words, "turn-2", "2026-10-15")]},
            call_brief={"profile_facts": {"room_area_m2": 25}})
        plan = prefetch_plan(state)
        self.assertEqual([(call["name"], call["args"]["sku"]) for call in plan],
                         [("pricing_get_quote", Y), ("inventory_check", Y)])

    def test_no_seen_fit_searches_the_category_and_an_explicit_question_still_reads_its_model(self):
        customer = HumanMessage(content="Nhà chị có bé nhỏ.", additional_kwargs={"turn_id": "turn-2"})
        state = _base_state([*_catalog_turn((X,)), customer], stage="S3",
                            product_focus={"sku": X, "recommended": X})
        plan = prefetch_plan(state)
        self.assertEqual([call["name"] for call in plan], ["catalog_search"])
        self.assertEqual(plan[0]["args"]["category"], _item(X)["category"])
        customer.content = "AirPure X còn hàng không em?"
        self.assertEqual({call["args"]["sku"] for call in prefetch_plan(state)}, {X})
        customer.content = "Mẫu này còn hàng không em?"
        self.assertEqual({call["args"]["sku"] for call in prefetch_plan(state)}, {X})

    def test_single_discussed_product_saved_when_no_prior_advised_exists(self):
        from ecommerce_callcenter_agent.agent.memory import candidates_for_turn
        from ecommerce_callcenter_agent.memory.sources import TurnSource

        state = {
            "session_id": "s",
            "turn_id": "t1",
            "call_date": "2026-10-16",
            "messages": [HumanMessage(content="Áo khoác gió Windbreak giặt máy có phai màu không em?",
                                      additional_kwargs={"turn_id": "t1"})],
            "final_response": "Dạ hiện em chưa có thông tin kiểm định giặt máy của áo khoác gió Windbreak ạ.",
            "perception": {"entities": []},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "call_brief": {},
            "product_focus": {"recommended": None, "discussed": "SKU-JK-WND", "alternatives": [],
                              "customer_chose": None, "turn_id": "t1"},
        }
        props_discussed = advised_candidates(state, TurnSource("s", "t1", date(2026, 10, 16)))
        self.assertEqual([c.value for c in props_discussed], ["SKU-JK-WND"])

        # Variant SKU syncs when customer switches to size L color be in turn 3.
        switch_state = {
            "session_id": "s",
            "turn_id": "t3",
            "call_date": "2026-10-16",
            "messages": [HumanMessage(content="Thôi chị thấy L màu be vẫn hợp hơn.",
                                      additional_kwargs={"turn_id": "t3"})],
            "perception": {"entities": [
                {"name": "size", "value": "L", "source_turn_id": "t3", "source_text": "L"},
                {"name": "color", "value": "be", "source_turn_id": "t3", "source_text": "màu be"},
            ]},
            "working_slots": {},
            "orchestration": {"tool_outcomes": []},
            "call_brief": {"profile_facts": {"product_advised": "SKU-JK-WND"}},
            "product_focus": {"sku": "SKU-JK-WND", "turn_id": "t3"},
        }
        props = candidates_for_turn(switch_state, TurnSource("s", "t3", date(2026, 10, 16)))
        variant_vals = [c.value for c in props if c.canonical_key == "commerce.variant_sku"]
        self.assertEqual(variant_vals, ["SKU-JK-WND-L-BE"])


if __name__ == "__main__":
    unittest.main()
