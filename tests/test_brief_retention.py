"""Compression is only good news if the brief still carries what the turn needs.

A 96% reduction proves nothing on its own: dropping everything compresses perfectly. These
tests pin the other half -- that the groups which must survive do survive, that what was
dropped is visible, and that the fact the turn is actually about is not the one cut.

The retention measure here is deliberately crude and local: each test states the facts the
turn needs and checks the brief still has them. A real retention number needs CCR, RQR and
TSR from a scenario run against a live model, which no unit test can stand in for.
"""
import unittest

from ecommerce_callcenter_agent.agent.brief import (
    MANDATORY_FIELDS, compact_call_brief, deployed_model, serialize_for_prompt,
)
from ecommerce_callcenter_agent.agent.budget import count_tokens


def tokens(brief) -> int:
    """Measured the way the brief measures itself.

    Counting with a different model here would compare two estimates and call the
    difference a bug -- which is exactly what it did the first time this was written.
    """
    return count_tokens([{"role": "system", "content": serialize_for_prompt(brief)}],
                        model=deployed_model())


def heavy_state(*, perception=None, must_not_ask=(), stale=(), facts=None):
    """A customer with a long history: 40 facts, 12 calls, 20 quotes, 10 orders."""
    return {
        "identity": {"status": "resolved", "customer_ref": "C001"},
        "perception": perception,
        "retrieval_context": {
            "policy": {"items": []},
            "episodic": {"items": [
                {"session_id": f"S{index:03d}", "date": "2026-10-20",
                 "channel": "hotline", "summary": "Khách trao đổi rất dài. " * 40,
                 "outcome": "hen_goi_lai"} for index in range(12)]},
            "profile": {"data": (facts if facts is not None else {
                f"fact_{index}": {"value": f"giá trị khá dài số {index}" * 6,
                                  "status": "usable"} for index in range(40)}),
                "must_not_ask": list(must_not_ask), "stale_warnings": list(stale)},
            "commerce": {
                "quotes_history": [
                    {"sku": f"SKU-{index}", "price_quoted_vnd": 1000000 + index,
                     "quoted_on": "2026-10-20"} for index in range(20)],
                "orders": [{"order_id": f"OD{index}", "status": "shipping"}
                           for index in range(10)],
                "journeys": [{"need_scope": "product:SKU-AP-X",
                              "pending_action": "Tiếp nối tư vấn", "blocker": None,
                              "is_stale": True}]},
            "semantic": {"items": [
                {"text": f"Ký ức số {index} " * 8, "scope": "profile",
                 "source_turn_ref": "t1"} for index in range(8)]},
            "status": {}}}


class MandatoryRetentionTests(unittest.TestCase):
    def test_every_mandatory_group_survives_the_heaviest_case(self):
        brief = compact_call_brief(heavy_state(
            must_not_ask=[f"slot_{index}" for index in range(10)],
            stale=["Khuyến mãi đã hết hạn."]))
        for field in MANDATORY_FIELDS:
            self.assertIn(field, brief)
        self.assertEqual(len(brief["must_not_ask"]), 10)
        self.assertIn("Khuyến mãi đã hết hạn.", brief["stale_warnings"])
        self.assertTrue(brief["open_blockers"])

    def test_mandatory_content_survives_even_an_impossible_budget(self):
        """When nothing can be cut far enough, the brief declares the overflow instead of
        cutting into what stops the agent re-asking.
        """
        brief = compact_call_brief(
            heavy_state(must_not_ask=[f"slot_{index}" for index in range(10)]),
            budget_tokens=50)
        self.assertEqual(brief["budget_status"], "mandatory_overflow")
        self.assertEqual(len(brief["must_not_ask"]), 10)


class RelevantFactRecallTests(unittest.TestCase):
    def test_the_fact_the_turn_asked_about_outranks_thirty_nine_others(self):
        """Truncation by key order would drop it; this is what ranking buys."""
        facts = {f"fact_{index}": {"value": "dài" * 20} for index in range(39)}
        facts["budget_vnd"] = {"value": 5000000, "status": "usable"}
        brief = compact_call_brief(heavy_state(
            facts=facts,
            perception={"intent": "khách hỏi về ngân sách",
                        "entities": [{"name": "budget_vnd"}]}))
        if brief["profile_facts"]:
            self.assertIn("budget_vnd", brief["profile_facts"],
                          "the one fact the turn is about must be the last to go")

    def test_a_tight_budget_trims_a_group_instead_of_dropping_all_of_it(self):
        """The retention fix. Emptying a group outright overshoots: a brief needing a
        few hundred fewer tokens would give up every fact it had, including the ranked
        one the turn is about, when trimming would have been enough.
        """
        facts = {f"fact_{index}": {"value": "giá trị khá dài" * 6, "status": "usable"}
                 for index in range(39)}
        facts["budget_vnd"] = {"value": 5000000, "status": "usable"}
        brief = compact_call_brief(
            heavy_state(facts=facts,
                        perception={"intent": "khách hỏi về ngân sách",
                                    "entities": [{"name": "budget_vnd"}]}),
            budget_tokens=500)
        self.assertTrue(brief["profile_facts"], "the group survived in part")
        self.assertIn("budget_vnd", brief["profile_facts"],
                      "and what survived is what the turn asked about")
        self.assertNotIn("profile_facts", brief.get("omitted_for_budget", []),
                         "a trimmed group is not an omitted one")

    def test_a_shed_group_is_visible_rather_than_silently_absent(self):
        """An agent that can see a group was dropped can ask or call a tool. One that
        cannot will answer as though the customer has no history.
        """
        brief = compact_call_brief(heavy_state(), budget_tokens=400)
        self.assertTrue(brief.get("omitted_for_budget"))
        for name in brief["omitted_for_budget"]:
            if not name.startswith("+"):
                self.assertFalse(brief[name], "a named group is actually empty")


class BudgetBookkeepingTests(unittest.TestCase):
    def test_the_note_about_shedding_does_not_grow_without_bound(self):
        """Otherwise the tighter the budget, the larger the share of it spent saying what
        the budget made us drop.
        """
        brief = compact_call_brief(heavy_state(), budget_tokens=120)
        self.assertLessEqual(len(brief.get("omitted_for_budget", [])), 4)
        self.assertGreaterEqual(len(brief["_budget_meta"]["shed"]),
                                len([name for name in brief.get("omitted_for_budget", [])
                                     if not name.startswith("+")]))

    def test_the_brief_reports_the_size_of_what_it_actually_sends(self):
        for limit in (200, 400, 800, 4000):
            with self.subTest(limit=limit):
                brief = compact_call_brief(heavy_state(), budget_tokens=limit)
                self.assertEqual(brief["_budget_meta"]["tokens_after"], tokens(brief))
                if "budget_status" not in brief:
                    self.assertLessEqual(tokens(brief), limit)

    def test_compression_is_reported_against_the_same_measure(self):
        brief = compact_call_brief(heavy_state())
        meta = brief["_budget_meta"]
        self.assertGreater(meta["tokens_before"], meta["tokens_after"])
        self.assertEqual(meta["counter"], "default")


if __name__ == "__main__":
    unittest.main()
