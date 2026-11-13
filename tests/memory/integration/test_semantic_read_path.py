"""The read half: the gate that bounds a recall, and the brief that merges three sources.

The write tests prove nothing unjustified reaches Mem0. These prove the other direction --
that what comes back is bounded, attributed, and never confused with a fact the store
stands behind.

``MemoryReadGate`` is covered here rather than in its own file because its only caller is
this path, and because the behaviour worth pinning is the ranking it produces for a real
turn, not the method in isolation.
"""
import unittest
from dataclasses import dataclass

from ecommerce_callcenter_agent.agent.brief import MAX_RECALLED, compact_call_brief
from ecommerce_callcenter_agent.memory.gate import MemoryReadGate


@dataclass(frozen=True)
class Fact:
    canonical_key: str
    btc_export_key: str
    status: str


FACTS = (
    Fact("commerce.order_id", "order_id", "usable"),
    Fact("need.budget_vnd", "budget_vnd", "stale"),
    Fact("trait.room_area_m2", "room_area_m2", "usable"),
    Fact("need.product_interest", "product_advised", "usable"),
)


class ReadGateTests(unittest.TestCase):
    def setUp(self):
        self.gate = MemoryReadGate()

    def select(self, **kwargs):
        defaults = {"intent": None, "entity_names": (), "facts": FACTS,
                    "episodes": (), "quotes": (), "journeys": ()}
        return self.gate.select(**{**defaults, **kwargs})

    def test_a_fact_the_turn_named_outranks_one_the_intent_merely_implies(self):
        selection = self.select(intent="hoi ve gia", entity_names=["room_area_m2"])
        self.assertEqual(selection.facts[0].canonical_key, "trait.room_area_m2")

    def test_a_stale_fact_is_carried_but_never_ahead_of_a_usable_one(self):
        """Stale is still worth having -- the brief marks it -- but it must not take the
        place of something the agent can rely on.
        """
        ranked = [fact.canonical_key for fact in self.select(intent="tu van san pham").facts]
        self.assertLess(ranked.index("need.product_interest"),
                        ranked.index("need.budget_vnd"))

    def test_prices_are_withheld_unless_the_turn_is_about_commerce(self):
        """A historical price offered unprompted is the single likeliest thing for the
        agent to quote as if it were current.
        """
        self.assertEqual(self.select(intent="chao hoi", quotes=(1, 2)).quotes, ())
        self.assertEqual(len(self.select(intent="hoi gia", quotes=(1, 2)).quotes), 2)

    def test_every_group_is_bounded_even_when_the_customer_has_a_long_history(self):
        selection = self.select(intent="hoi gia", episodes=tuple(range(20)),
                                quotes=tuple(range(20)), journeys=tuple(range(20)))
        self.assertEqual(len(selection.facts), min(len(FACTS), self.gate.max_profile_facts))
        self.assertEqual(len(selection.episodes), self.gate.max_episodes)
        self.assertEqual(len(selection.quotes), self.gate.max_quotes)
        self.assertEqual(len(selection.journeys), self.gate.max_journeys)

    def test_the_same_inputs_always_produce_the_same_projection(self):
        """A brief that reorders between runs makes an evaluation difference unreadable."""
        first = self.select(intent="tu van", entity_names=["budget_vnd"])
        second = self.select(intent="tu van", entity_names=["budget_vnd"])
        self.assertEqual([fact.canonical_key for fact in first.facts],
                         [fact.canonical_key for fact in second.facts])


def state(*, resolved=True, semantic=None, profile=None):
    return {
        "identity": {"status": "resolved" if resolved else "unverified",
                     "customer_ref": "cust-1" if resolved else None},
        "retrieval_context": {
            "profile": profile or {"data": {}, "must_not_ask": ["room_area_m2"],
                                   "stale_warnings": [], "open_questions": []},
            "episodic": {"items": []},
            "commerce": {"quotes_history": [], "orders": [], "journeys": []},
            "semantic": {"items": semantic or []},
        },
    }


def memory(text, scope="profile", turn="t1"):
    return {"text": text, "scope": scope, "source_turn_ref": turn,
            "memory_id": f"m-{abs(hash(text)) % 1000}"}


class BriefMergeTests(unittest.TestCase):
    def test_semantic_memories_reach_the_prompt_under_their_own_heading(self):
        """Merging them into ``profile_facts`` would present a paraphrase with no status
        and no TTL as something the store stands behind.
        """
        brief = compact_call_brief(state(semantic=[memory("Khách cần máy cho phòng 25m2")]))
        self.assertEqual(len(brief["recalled"]), 1)
        self.assertEqual(brief["recalled"][0]["source_turn_ref"], "t1")
        self.assertNotIn("Khách cần máy", str(brief["profile_facts"]))

    def test_an_unresolved_caller_gets_no_semantic_memory_either(self):
        """The read gate's first rule, checked at the last point before the prompt."""
        brief = compact_call_brief(state(resolved=False, semantic=[memory("bí mật")]))
        self.assertFalse(brief["available"])
        self.assertNotIn("recalled", brief)
        self.assertNotIn("bí mật", str(brief))

    def test_the_same_memory_held_in_both_scopes_appears_once(self):
        brief = compact_call_brief(state(semantic=[
            memory("Khách ở quận 7", "profile"),
            memory("khách ở  Quận 7", "episodic")]))
        self.assertEqual(len(brief["recalled"]), 1)

    def test_recall_is_capped_independently_of_how_much_mem0_returns(self):
        brief = compact_call_brief(state(
            semantic=[memory(f"Ký ức số {index}") for index in range(20)]))
        self.assertEqual(len(brief["recalled"]), MAX_RECALLED)

    def test_recall_is_the_first_thing_dropped_when_the_brief_will_not_fit(self):
        """It is the only group in the brief that is a paraphrase rather than a record,
        so it costs the least to lose and risks the least by being lost.
        """
        crowded = state(
            semantic=[memory("Khách từng than phiền về thời gian giao hàng")],
            profile={"data": {f"key_{index}": {"value": "x" * 60, "status": "usable"}
                              for index in range(40)},
                     "must_not_ask": [], "stale_warnings": [], "open_questions": []})
        brief = compact_call_brief(crowded, budget=200)
        self.assertIn("recalled", brief.get("omitted_for_budget", []))
        self.assertEqual(brief["recalled"], [])

    def test_a_turn_with_no_semantic_memory_still_produces_a_brief(self):
        brief = compact_call_brief(state())
        self.assertTrue(brief["available"])
        self.assertEqual(brief["recalled"], [])
        self.assertEqual(brief["must_not_ask"], ["room_area_m2"])


if __name__ == "__main__":
    unittest.main()
