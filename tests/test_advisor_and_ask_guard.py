"""Consultation completion and the no-re-asking guard, over the real catalog.

Parameterised over catalog products and needs, not over a scenario: whatever the room,
child and budget, the recommendation is the single product that satisfies the needs the
catalog can test, and a reply never asks again for what the call already knows.
"""
import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.advisor import recommendation
from ecommerce_callcenter_agent.agent.ask_guard import drop_redundant_questions, redundant_questions
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver

RESOLVER = default_resolver()
WITH_AREA = [p for p in RESOLVER.products.values()
             if "room_area_m2" in p["attributes"] and not p["attributes"].get("discontinued")]


def catalog_result(items):
    rows = [{"sku": p["sku"], "name": p["name"], "list_price_vnd": p["list_price_vnd"],
             "attributes": p["attributes"], "variants": []} for p in items]
    return [AIMessage(content="", tool_calls=[{"id": "cs", "name": "catalog_search", "args": {}}]),
            ToolMessage(content=json.dumps({"ok": True, "data": {"items": rows, "total": len(rows)}}),
                        tool_call_id="cs")]


def state_with(needs: dict, items=WITH_AREA, brief=None):
    slots = {f"session:self/{name}": {"name": name, "scope": "session:self", "value": value,
                                      "status": "stated", "evidence": [], "source_turn_id": "t1"}
             for name, value in needs.items()}
    return {"turn_id": "t1", "messages": [HumanMessage(content="tư vấn giúp", additional_kwargs={"turn_id": "t1"}),
                                          *catalog_result(items)],
            "working_slots": slots, "call_brief": brief or {}, "perception": {"entities": []},
            "cart": [], "identity": {"status": "resolved"}, "orchestration": {"tool_outcomes": []}}


class AdvisorTests(unittest.TestCase):
    def test_recommendation_satisfies_every_testable_need(self):
        self.assertGreaterEqual(len(WITH_AREA), 4)
        for area in sorted({p["attributes"]["room_area_m2"] for p in WITH_AREA}):
            for children in (False, True):
                with self.subTest(area=area, children=children):
                    pick = recommendation(state_with({"room_area_m2": area, "has_children": children}))
                    if pick is None:
                        continue
                    attrs = RESOLVER.product(pick["sku"])["attributes"]
                    self.assertGreaterEqual(attrs["room_area_m2"], area)
                    if children:
                        self.assertTrue(attrs.get("child_safe_lock"))

    def test_budget_prefers_a_fitting_machine_within_budget(self):
        cheapest = min(WITH_AREA, key=lambda p: p["list_price_vnd"])
        area = cheapest["attributes"]["room_area_m2"]
        pick = recommendation(state_with({"room_area_m2": area, "budget_vnd": cheapest["list_price_vnd"]}))
        self.assertIsNotNone(pick)
        self.assertLessEqual(RESOLVER.product(pick["sku"])["list_price_vnd"],
                             cheapest["list_price_vnd"] * 1.10)

    def test_no_needs_or_no_fit_means_no_recommendation(self):
        self.assertIsNone(recommendation(state_with({})))
        biggest = max(p["attributes"]["room_area_m2"] for p in WITH_AREA)
        self.assertIsNone(recommendation(state_with({"room_area_m2": biggest + 50})))

    def test_needs_from_an_earlier_call_count(self):
        area = WITH_AREA[0]["attributes"]["room_area_m2"]
        pick = recommendation(state_with({}, brief={"profile_facts": {"room_area_m2": {"value": area}}}))
        self.assertIsNotNone(pick)


class AskGuardTests(unittest.TestCase):
    def test_known_need_and_known_product_are_not_asked_again(self):
        state = state_with({"room_area_m2": 20})
        reply = "Dạ phòng mình bao nhiêu mét vuông ạ? Em gợi ý mẫu phù hợp nhé."
        self.assertEqual([q["slot"] for q in redundant_questions(reply, state)], ["room_area_m2"])
        self.assertNotIn("bao nhiêu", drop_redundant_questions(reply, state))

    def test_product_under_discussion_is_not_asked_again(self):
        sku = WITH_AREA[0]["sku"]
        state = state_with({}, brief={"products_advised": [{"sku": sku, "price_quoted_vnd": 1}],
                                      "is_returning": True})
        reply = "Dạ chị đang hỏi máy lọc không khí nào ạ?"
        self.assertEqual([q["slot"] for q in redundant_questions(reply, state)], ["product_advised"])

    def test_unknown_slots_and_confirmations_are_allowed(self):
        state = state_with({"room_area_m2": 20})
        self.assertEqual(redundant_questions("Nhà mình có bé nhỏ không ạ?", state), [])
        self.assertEqual(redundant_questions("Phòng mình vẫn khoảng 20 mét vuông đúng không ạ?", state), [])

    def test_final_reply_keeps_the_answer_and_removes_the_known_question(self):
        from ecommerce_callcenter_agent.agent.nodes.respond import finalize_reply

        state = state_with({"room_area_m2": 20})
        text = "Dạ, mẫu này có chế độ ngủ ạ. Phòng nhà mình rộng bao nhiêu mét vuông ạ?"
        self.assertEqual(finalize_reply(text, state), "Dạ, mẫu này có chế độ ngủ ạ.")

    def test_a_shipping_district_does_not_supply_the_full_delivery_address(self):
        state = state_with({}, brief={"profile_facts": {"delivery_area": "Đống Đa, Hà Nội"}})
        self.assertEqual(redundant_questions("Chị cho em xin địa chỉ giao hàng cụ thể ở đâu ạ?", state), [])

    def test_stale_fact_does_not_block_an_open_question(self):
        state = state_with({}, brief={"profile_facts": {"room_area_m2": 20},
                                      "must_not_ask": ["room_area_m2"],
                                      "stale_warnings": ["room_area_m2"]})
        self.assertEqual(redundant_questions("Phòng nhà mình rộng bao nhiêu mét vuông ạ?", state), [])

    def test_a_different_room_does_not_reuse_the_old_measurement(self):
        from ecommerce_callcenter_agent.agent.advisor import _needs
        from ecommerce_callcenter_agent.agent.request import conversation_brief

        state = state_with({}, brief={"profile_facts": {"room_area_m2": 12},
                                      "is_returning": True, "must_not_ask": ["room_area_m2"]})
        earlier = HumanMessage(content="Phòng ngủ 12m2 em nhé.",
                               additional_kwargs={"turn_id": "earlier"})
        current = HumanMessage(content="Giờ chị muốn để máy ở phòng khách.",
                               additional_kwargs={"turn_id": "t1"})
        state["messages"] = [earlier, current]
        question = "Phòng khách nhà chị rộng bao nhiêu mét vuông ạ?"
        self.assertNotIn("room_area_m2", _needs(state))
        self.assertNotIn("room_area_m2", conversation_brief(state).get("profile_facts", {}))
        self.assertEqual(redundant_questions(question, state), [])
        next_turn = {**state, "turn_id": "t2", "messages": [
            *state["messages"], HumanMessage(content="Giá sao em?", additional_kwargs={"turn_id": "t2"})]}
        self.assertNotIn("room_area_m2", _needs(next_turn))

        current.content = "Giờ chị muốn để lại máy ở phòng ngủ."
        self.assertEqual(_needs(state)["room_area_m2"], 12)


if __name__ == "__main__":
    unittest.main()
