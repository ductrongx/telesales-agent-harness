"""The brief's refusals: what it will not merge, will not guess, and will not leak.

The budget tests in ``test_call_brief`` prove the brief stays small. These prove it stays
*correct* while doing so -- which is the harder half, because every compression step is a
chance to merge two facts that are not the same fact.

The decisive ones are the negation and amount cases. A brief that deduplicated by text
similarity would call "có trẻ nhỏ" and "không có trẻ nhỏ" one memory and drop whichever
came second, and nothing downstream could detect it.
"""
import json
import unittest

from ecommerce_callcenter_agent.agent.brief import (
    MANDATORY_FIELDS, canonical_name, compact_call_brief, prompt_brief,
    serialize_for_prompt,
)


def state(*, facts=None, semantic=(), quotes=(), orders=(), episodes=(),
          perception=None, customer="C001", must_not_ask=()):
    return {
        "identity": {"status": "resolved", "customer_ref": customer},
        "perception": perception,
        "retrieval_context": {
            "policy": {"items": [], "sources": [], "refreshed_for_turn_id": None},
            "episodic": {"items": list(episodes)},
            "profile": {"data": dict(facts or {}), "customer_ref": customer,
                        "must_not_ask": list(must_not_ask), "stale_warnings": []},
            "commerce": {"quotes_history": list(quotes), "orders": list(orders),
                         "journeys": []},
            "semantic": {"items": list(semantic)},
            "status": {},
        },
    }


def memory(text, **extra):
    return {"text": text, "scope": "profile", "source_turn_ref": "t1", **extra}


class WithdrawalTests(unittest.TestCase):
    def test_a_superseded_fact_is_dropped(self):
        brief = compact_call_brief(state(facts={
            "budget_vnd": {"value": 5000000, "status": "superseded"},
            "room_area_m2": {"value": 25, "status": "usable"}}))
        self.assertNotIn("budget_vnd", brief["profile_facts"])
        self.assertIn("room_area_m2", brief["profile_facts"])

    def test_a_stale_fact_is_kept(self):
        """Stale is labelled upstream and still useful. Dropping it silently would turn
        an uncertain preference into no information.
        """
        brief = compact_call_brief(state(facts={
            "budget_vnd": {"value": 5000000, "status": "stale"}}))
        self.assertIn("budget_vnd", brief["profile_facts"])

    def test_two_conflicting_active_facts_are_both_carried(self):
        """The brief must not guess which is newer. Reconciliation is ProfileService's
        job; a prompt-facing projection inventing an answer would hide the upstream bug.
        """
        brief = compact_call_brief(state(facts={
            "color": {"value": "trắng", "status": "usable"},
            "colour": {"value": "đen", "status": "usable"}}))
        self.assertEqual(len(brief["profile_facts"]), 2)


class CustomerScopeTests(unittest.TestCase):
    def test_a_record_naming_a_different_customer_is_excluded(self):
        brief = compact_call_brief(state(
            facts={"budget_vnd": {"value": 5000000, "customer_ref": "C999"}},
            semantic=[memory("Khách kia thích màu đỏ", customer_id="C999")],
            quotes=[{"sku": "SKU-X", "price_quoted_vnd": 1, "customer_ref": "C999"}]))
        self.assertEqual(brief["profile_facts"], {})
        self.assertEqual(brief["recalled"], [])
        self.assertEqual(brief["products_advised"], [])
        self.assertNotIn("C999", json.dumps(brief, ensure_ascii=False))

    def test_a_record_with_no_customer_id_is_not_treated_as_a_mismatch(self):
        """Most rows carry none, because retrieval already scoped the query. Refusing
        them would empty the brief.
        """
        brief = compact_call_brief(state(
            facts={"room_area_m2": {"value": 25}},
            semantic=[memory("Khách cần máy cho phòng ngủ")]))
        self.assertIn("room_area_m2", brief["profile_facts"])
        self.assertEqual(len(brief["recalled"]), 1)


class DeduplicationTests(unittest.TestCase):
    def test_a_semantic_copy_of_an_sql_fact_is_dropped_sql_wins(self):
        brief = compact_call_brief(state(
            facts={"room_area_m2": {"value": 25}},
            semantic=[memory("Phòng 25m2", key="room_area_m2", value=25)]))
        self.assertIn("room_area_m2", brief["profile_facts"])
        self.assertEqual(brief["recalled"], [])

    def test_an_alias_of_the_same_relation_counts_as_one_subject(self):
        """``ngan_sach`` and ``budget_vnd`` are one relation spelled two ways; carrying
        both spends the budget twice on one fact.
        """
        self.assertEqual(canonical_name("ngan_sach"), "budget_vnd")
        brief = compact_call_brief(state(
            facts={"budget_vnd": {"value": 5000000}},
            semantic=[memory("Ngân sách 5 triệu", key="ngan_sach", value=5000000)]))
        self.assertEqual(brief["recalled"], [])

    def test_what_the_customer_wanted_is_not_what_the_agent_recommended(self):
        """Two different relations between two different pairs of things. Aliasing them
        would let a recommendation be graded as something the customer asked for --
        wrong in the episode history and wrong in CCR.
        """
        self.assertNotEqual(canonical_name("product_interest"),
                            canonical_name("product_advised"))
        brief = compact_call_brief(state(
            facts={"product_advised": {"value": "SKU-AP-Y"}},
            semantic=[memory("Khách hỏi về SKU-AP-X", key="product_interest",
                             value="SKU-AP-X")]))
        self.assertEqual(len(brief["recalled"]), 1)
        self.assertIn("SKU-AP-X", brief["recalled"][0]["text"])

    def test_the_same_value_about_two_different_subjects_is_two_facts(self):
        """``room_area_m2 = 25`` of the bedroom and of the living room are not one fact.
        A dedup key that ignored the subject would keep whichever arrived first.
        """
        brief = compact_call_brief(state(
            facts={"room_area_m2": {"value": 25, "subject_ref": "phong_ngu"}},
            semantic=[memory("Phòng khách 25m2", key="room_area_m2", value=25,
                             subject_ref="phong_khach")]))
        self.assertEqual(len(brief["recalled"]), 1)

    def test_the_same_value_about_the_same_subject_is_one_fact(self):
        brief = compact_call_brief(state(
            facts={"room_area_m2": {"value": 25, "subject_ref": "phong_ngu"}},
            semantic=[memory("Phòng ngủ 25m2", key="room_area_m2", value=25,
                             subject_ref="phong_ngu")]))
        self.assertEqual(brief["recalled"], [])

    def test_an_episodic_memory_is_not_deduplicated_against_a_profile_fact(self):
        """Something said in one call is not the same record as a standing profile fact,
        even when the words match -- the episode is evidence of when it was said.
        """
        brief = compact_call_brief(state(
            facts={"budget_vnd": {"value": 5000000}},
            semantic=[{"text": "Lần trước khách nói ngân sách 5 triệu",
                       "scope": "episodic", "source_turn_ref": "t1",
                       "key": "budget_vnd", "value": 5000000}]))
        self.assertEqual(len(brief["recalled"]), 1)

    def test_a_negated_value_is_not_a_duplicate_of_the_positive_one(self):
        """The decisive refusal. Text similarity would merge these and silently keep
        whichever arrived first.
        """
        brief = compact_call_brief(state(
            facts={"has_children": {"value": "có trẻ nhỏ"}},
            semantic=[memory("Không có trẻ nhỏ", key="has_children",
                             value="không có trẻ nhỏ")]))
        self.assertEqual(len(brief["recalled"]), 1)

    def test_two_different_amounts_are_two_facts(self):
        brief = compact_call_brief(state(
            facts={"budget_vnd": {"value": 5000000}},
            semantic=[memory("Ngân sách 6 triệu", key="budget_vnd", value=6000000)]))
        self.assertEqual(len(brief["recalled"]), 1)

    def test_the_same_sentence_twice_appears_once(self):
        brief = compact_call_brief(state(
            semantic=[memory("Khách ở quận 7"), memory("khách ở  Quận 7.")]))
        self.assertEqual(len(brief["recalled"]), 1)


class RankingTests(unittest.TestCase):
    PERCEPTION = {"intent": "hỏi về ngân sách",
                  "entities": [{"name": "room_area_m2", "value": 25}]}

    def _facts(self):
        return {f"other_{index}": {"value": index} for index in range(10)} | {
            "room_area_m2": {"value": 25}}

    def test_a_fact_the_turn_named_survives_the_cap(self):
        """Truncating by key order alone would drop the one fact the turn is about."""
        brief = compact_call_brief(state(facts=self._facts(),
                                         perception=self.PERCEPTION))
        self.assertIn("room_area_m2", brief["profile_facts"])

    def test_without_perception_the_order_is_still_total_and_stable(self):
        first = compact_call_brief(state(facts=self._facts()))
        second = compact_call_brief(state(facts=self._facts()))
        self.assertEqual(list(first["profile_facts"]), list(second["profile_facts"]))


class RenderingTests(unittest.TestCase):
    def test_empty_optional_fields_do_not_spend_budget(self):
        brief = compact_call_brief(state(quotes=[
            {"sku": "SKU-AP-X", "price_quoted_vnd": 4890000, "quoted_on": "2026-10-20",
             "promo_code": None, "variant_sku": None}]))
        advised = brief["products_advised"][0]
        self.assertNotIn("promo_code", advised)
        self.assertNotIn("variant_sku", advised)
        self.assertEqual(advised["price_quoted_vnd"], 4890000)

    def test_a_quote_is_labelled_quoted_and_never_current(self):
        brief = compact_call_brief(state(quotes=[
            {"sku": "SKU-AP-X", "price_quoted_vnd": 4890000, "quoted_on": "2026-10-20"}]))
        advised = brief["products_advised"][0]
        self.assertEqual(advised["price_status"], "quoted")
        self.assertFalse(advised["is_current_price"])


class BudgetSignalTests(unittest.TestCase):
    def test_diagnostics_never_reach_the_prompt(self):
        brief = compact_call_brief(state(facts={"room_area_m2": {"value": 25}}))
        self.assertIn("_budget_meta", brief)
        self.assertNotIn("_budget_meta", prompt_brief(brief))
        self.assertNotIn("_budget_meta", serialize_for_prompt(brief))

    def test_the_injected_counter_is_the_one_used(self):
        """A deployment measures its own model. If the injection were ignored, a brief
        could pass the budget here and blow it in the real request.
        """
        calls = []

        def counter(text: str) -> int:
            calls.append(text)
            return 10_000  # everything is over budget

        brief = compact_call_brief(
            state(facts={"room_area_m2": {"value": 25}}, must_not_ask=["room_area_m2"]),
            budget_tokens=800, count_tokens=counter)
        self.assertTrue(calls)
        self.assertEqual(brief["_budget_meta"]["counter"], "injected")
        self.assertEqual(brief["budget_status"], "mandatory_overflow")

    def test_overflow_reports_what_the_mandatory_set_alone_costs(self):
        brief = compact_call_brief(
            state(must_not_ask=[f"slot_dài_{index}" * 8 for index in range(60)]),
            budget_tokens=200)
        meta = brief["_budget_meta"]
        self.assertEqual(meta["limit"], 200)
        self.assertGreater(meta["mandatory_tokens"], 200,
                           "the must-keep set is what does not fit")
        self.assertEqual(brief["budget_status"], "mandatory_overflow")

    def test_what_was_measured_is_what_the_prompt_receives(self):
        """The invariant the budget is worth anything only if it holds.

        ``available`` and ``omitted_for_budget`` are part of the prompt too. Measuring
        before they are added, then appending them, reports a brief as fitting when the
        object that actually reaches the model does not -- and the overflow signal never
        fires, because the final check ran on a smaller object.
        """
        counts = []

        def counter(text: str) -> int:
            counts.append(len(text))
            return len(text)

        crowded = state(
            facts={f"fact_{index}": {"value": "giá trị khá dài" * 6}
                   for index in range(40)},
            quotes=[{"sku": f"SKU-{index}", "price_quoted_vnd": 1000000 + index,
                     "quoted_on": "2026-10-20"} for index in range(20)],
            orders=[{"order_id": f"OD{index}", "status": "shipping"}
                    for index in range(10)],
            semantic=[memory(f"Ký ức số {index} " * 8) for index in range(8)],
            must_not_ask=[f"slot_{index}" for index in range(10)])
        brief = compact_call_brief(crowded, budget_tokens=1200, count_tokens=counter)

        actual = len(serialize_for_prompt(brief))
        self.assertEqual(brief["_budget_meta"]["tokens_after"], actual,
                         "the reported size is the serialized size")
        if "budget_status" not in brief:
            self.assertLessEqual(actual, 1200)

    def test_the_mandatory_fields_are_never_shed(self):
        crowded = state(
            facts={f"fact_{index}": {"value": "giá trị dài" * 20} for index in range(40)},
            semantic=[memory(f"Ký ức dài số {index} " * 20) for index in range(10)],
            must_not_ask=["room_area_m2", "budget_vnd"])
        brief = compact_call_brief(crowded, budget_tokens=300)
        self.assertEqual(brief["must_not_ask"], ["room_area_m2", "budget_vnd"])
        for field in MANDATORY_FIELDS:
            self.assertIn(field, brief)
        self.assertIn("recalled", brief["omitted_for_budget"])
        self.assertEqual(brief["omitted_for_budget"][0], "recalled",
                         "the paraphrase goes before any record does")


if __name__ == "__main__":
    unittest.main()
