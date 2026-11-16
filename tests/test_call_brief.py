"""The Compact Call Brief: what memory is allowed to tell one turn, and at what cost.

The brief replaced three raw state groups in the prompt, so these tests are mostly about
what it refuses to do: grow without bound, speak before identity is settled, state a stored
price as a current one, or shed the fields that stop the agent re-asking.
"""
import json
import unittest

from ecommerce_callcenter_agent.agent.brief import (
    BRIEF_BUDGET_TOKENS, compact_call_brief, prompt_brief, serialize_for_prompt,
)
from ecommerce_callcenter_agent.agent.budget import count_tokens


def state(*, status="resolved", facts=None, episodes=(), quotes=(), journeys=(),
          must_not_ask=(), stale=(), open_questions=(), orders=()):
    return {
        "identity": {"status": status, "customer_ref": "C001" if status == "resolved" else None},
        "retrieval_context": {
            "policy": {"items": [], "sources": [], "refreshed_for_turn_id": None},
            "episodic": {"items": list(episodes), "sources": [], "snapshot_scope": None},
            "profile": {"data": dict(facts or {}), "customer_ref": "C001", "version": 1,
                        "must_not_ask": list(must_not_ask), "stale_warnings": list(stale),
                        "open_questions": list(open_questions)},
            "commerce": {"quotes_history": list(quotes), "orders": list(orders),
                         "journeys": list(journeys)},
            "status": {},
        },
    }


def episode(session="S001", date="2026-10-20", summary="Khách hỏi máy lọc, hẹn gọi lại."):
    return {"session_id": session, "date": date, "channel": "hotline",
            "summary": summary, "summary_state": "complete", "outcome": "hen_goi_lai"}


def quote(sku="SKU-AP-X", price=4890000, on="2026-10-20"):
    return {"sku": sku, "variant_sku": None, "price_quoted_vnd": price,
            "promo_code": None, "quoted_on": on, "is_current_price": False}


def size(brief):
    """Measured on exactly what the prompt gets, diagnostics excluded.

    Measuring the raw object would count ``_budget_meta``, which never reaches a model,
    and would report a brief as over budget that is not.
    """
    return count_tokens([{"role": "system", "content": serialize_for_prompt(brief)}])


class IdentityTests(unittest.TestCase):
    def test_an_unresolved_speaker_is_told_nothing_about_the_customer(self):
        """A filter, not a warning. A brief the model is asked not to use is one it reads."""
        brief = compact_call_brief(state(status="ambiguous",
                                         facts={"budget_vnd": {"value": 5000000}},
                                         episodes=[episode()], quotes=[quote()]))
        self.assertFalse(brief["available"])
        self.assertNotIn("profile_facts", brief)
        self.assertNotIn("5000000", json.dumps(brief, ensure_ascii=False))

    def test_a_resolved_customer_with_no_history_is_not_a_returning_one(self):
        brief = compact_call_brief(state())
        self.assertTrue(brief["available"])
        self.assertFalse(brief["is_returning"])
        self.assertEqual(brief["n_previous_sessions"], 0)
        self.assertIsNone(brief["last_session"])


class ContentTests(unittest.TestCase):
    def test_a_stored_quote_is_dated_and_never_offered_as_the_current_price(self):
        """The one figure in here a model could misread as an answer about today."""
        brief = compact_call_brief(state(quotes=[quote()]))
        advised = brief["products_advised"][0]
        self.assertEqual(advised["quoted_on"], "2026-10-20")
        self.assertFalse(advised["is_current_price"])

    def test_a_quiet_journey_is_offered_as_stale_rather_than_as_a_live_plan(self):
        brief = compact_call_brief(state(journeys=[{
            "need_scope": "product:SKU-AP-X", "status": "waiting_decision",
            "pending_action": "Tiếp nối tư vấn máy lọc", "blocker": None,
            "episodes": 1, "last_activity_at": "2026-10-20T08:00:00+07:00",
            "is_stale": True}]))
        self.assertTrue(brief["open_blockers"])
        self.assertTrue(any("xác nhận lại" in warning for warning in brief["stale_warnings"]))
        self.assertEqual(brief["suggested_next_action"], "Tiếp nối tư vấn máy lọc")
    def test_known_stale_and_open_slots_remain_distinct_for_decisions(self):
        brief = compact_call_brief(state(
            facts={"room_area_m2": {"value": 25, "status": "usable"},
                   "budget_vnd": {"value": 5_000_000, "status": "stale"}},
            must_not_ask=["room_area_m2", "budget_vnd"],
            stale=["budget_vnd cần xác nhận lại"],
            open_questions=["color khách đã phủ nhận, cần hỏi lại"]))
        self.assertEqual(brief["profile_facts"]["room_area_m2"]["value"], 25)
        self.assertEqual(brief["profile_facts"]["budget_vnd"]["status"], "stale")
        self.assertIn("room_area_m2", brief["must_not_ask"])
        self.assertIn("budget_vnd cần xác nhận lại", brief["stale_warnings"])
        self.assertEqual(brief["open_questions"],
                         ["color khách đã phủ nhận, cần hỏi lại"])

    def test_pending_order_reference_is_visible_only_for_resolved_identity(self):
        order = {"order_id": "ORD-123", "variant_sku": "SKU-1", "status": "committed"}
        brief = compact_call_brief(state(orders=[order]))
        self.assertEqual(brief["orders"], [order])
        hidden = compact_call_brief(state(status="ambiguous", orders=[order]))
        self.assertNotIn("ORD-123", json.dumps(hidden))


    def test_the_most_recent_call_is_the_one_summarised(self):
        brief = compact_call_brief(state(episodes=[
            episode("S002", "2026-10-24", "Khách đổi sang bản trắng."),
            episode("S001", "2026-10-20", "Khách hỏi máy lọc, hẹn gọi lại.")]))
        self.assertEqual(brief["n_previous_sessions"], 2)
        self.assertEqual(brief["last_session"]["session_id"], "S002")


class BudgetTests(unittest.TestCase):
    def _crowded(self):
        return state(
            facts={f"fact_{index}": {"value": f"giá trị khá dài số {index}" * 6,
                                     "status": "usable", "source": f"call_1#turn{index}"}
                   for index in range(40)},
            episodes=[episode(f"S{index:03d}", "2026-10-20", "Khách trao đổi rất dài. " * 40)
                      for index in range(12)],
            quotes=[quote(f"SKU-{index}", 1000000 + index, "2026-10-20") for index in range(20)],
            orders=[{"order_id": f"OD{index}", "variant_sku": "v", "status": "shipping"}
                    for index in range(10)],
            must_not_ask=[f"slot_{index}" for index in range(10)],
            stale=["Khuyến mãi đã hết hạn."])

    def test_a_long_history_still_costs_a_bounded_number_of_tokens(self):
        """The whole point: a customer with twelve past calls must not cost twelve times
        a customer with one.
        """
        self.assertLessEqual(size(compact_call_brief(self._crowded())), BRIEF_BUDGET_TOKENS)

    def test_what_stops_the_agent_re_asking_is_never_what_gets_shed(self):
        brief = compact_call_brief(self._crowded())
        self.assertEqual(len(brief["must_not_ask"]), 10)
        self.assertIn("Khuyến mãi đã hết hạn.", brief["stale_warnings"])

    def test_the_fields_that_were_dropped_are_named_rather_than_counted(self):
        """So the agent can ask, or call a tool, for the thing that is missing."""
        brief = compact_call_brief(self._crowded())
        self.assertTrue(brief["omitted_for_budget"])
        self.assertEqual(brief["omitted_for_budget"][0], "orders")
        for field in brief["omitted_for_budget"]:
            self.assertIn(field, ("orders", "products_advised", "profile_facts",
                                  "last_session"))

    def test_a_small_brief_sheds_nothing_and_says_nothing_about_shedding(self):
        brief = compact_call_brief(state(episodes=[episode()], quotes=[quote()]))
        self.assertNotIn("omitted_for_budget", brief)
        self.assertNotIn("budget_status", brief)

    def test_a_must_keep_set_that_will_not_fit_is_declared_not_truncated(self):
        """Cutting into must_not_ask to hit a number would trade a visible problem for an
        invisible one: the agent would re-ask and nothing would say why.
        """
        crowded = state(must_not_ask=[f"slot_rất_dài_số_{index}" * 8 for index in range(60)])
        brief = compact_call_brief(crowded, budget=200)
        self.assertEqual(len(brief["must_not_ask"]), 60)
        # Over budget is not the same as needing to ask the customer something, and the
        # two must not share a flag: one is a prompt-size problem, the other a
        # conversational one.
        self.assertEqual(brief["budget_status"], "mandatory_overflow")
        self.assertNotIn("needs_clarification", brief)


if __name__ == "__main__":
    unittest.main()
