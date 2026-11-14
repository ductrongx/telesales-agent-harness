"""The read half: what comes back from Mem0, and how the brief merges it.

The write tests prove nothing unjustified reaches Mem0. These prove the other direction --
that what comes back is bounded, attributed, and never confused with a fact the store
stands behind.

Ranking and bounding are asserted in ``test_brief_semantics`` and ``test_brief_retention``,
where they now live: the brief does that work itself, so a separate gate ranking the same
facts under the same cap was a second answer to one question.
"""
import unittest

from ecommerce_callcenter_agent.agent.brief import MAX_RECALLED, compact_call_brief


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
