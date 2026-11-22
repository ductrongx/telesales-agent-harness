"""The data block carries facts for the reply, not the host's bookkeeping.

Measured on the BTC sample (2026-11-22): about half of the policy context was file paths,
classifications, a second list of the same sources and the packing budget, and a resolved
caller's record repeated their identifiers. None of it changes what the agent may say, and
the data block is the part of every request that is never cached.
"""
import unittest

from ecommerce_callcenter_agent.agent.brief import prompt_brief
from ecommerce_callcenter_agent.agent.nodes.retrieval import retrieval_projection
from ecommerce_callcenter_agent.agent.request import _identity_view

CHUNK = {"chunk_id": "KM-07", "title": "Quà tặng kèm", "document_title": "Điều khoản KM",
         "content": "Quà tặng chỉ tặng khi sản phẩm chính còn hàng.",
         "source": "dataset/btc/policy/dieu-khoan-khuyen-mai.md", "classification": "public",
         "metadata": {"effective_from": "2026-10-01", "warnings": ["descriptive only"]}}


def retrieval(status_extra=None):
    return {"retrieval_context": {
        "policy": {"items": [CHUNK], "sources": [{"chunk_id": "KM-07"}, {"chunk_id": "FAQ-15"}],
                   "refreshed_for_turn_id": "t2", "budget": {"budget": 600, "omitted": ["FAQ-15"]}},
        "status": {"policy_turn_id": "t2", "episodic_scope": {"session_id": "s"},
                   "errors": [], "policy_status": "ok", "profile_status": "refreshed",
                   "episodic_source": "memory_store", **(status_extra or {})}}}


class PolicyContextTests(unittest.TestCase):
    def test_the_clause_and_its_dates_stay(self):
        item = retrieval_projection(retrieval())["policy"]["items"][0]
        self.assertEqual(item, {"chunk_id": "KM-07", "title": "Quà tặng kèm",
                                "document_title": "Điều khoản KM",
                                "content": CHUNK["content"], "effective_from": "2026-10-01"})

    def test_bookkeeping_is_left_out(self):
        view = retrieval_projection(retrieval())
        self.assertEqual(set(view["policy"]), {"items"})
        self.assertEqual(view["status"], {"policy_status": "ok", "profile_status": "refreshed"})

    def test_a_failed_lookup_is_still_said(self):
        view = retrieval_projection(retrieval({"errors": ["policy:timeout"],
                                               "policy_status": "error"}))
        self.assertEqual(view["status"]["errors"], ["policy:timeout"])
        self.assertEqual(view["status"]["policy_status"], "error")


class IdentityViewTests(unittest.TestCase):
    def identity(self, *matches, status="resolved"):
        return {"status": status, "customer_ref": "C007", "identifiers": {"phone_ref": "[[PHONE_1]]"},
                "reason": status, "matches": list(matches)}

    def test_one_resolved_record_keeps_only_how_to_address_them(self):
        match = {"customer_ref": "C007", "identifiers": {"phone_ref": "[[PHONE_1]]"},
                 "customer_data": {"name": "[[NAME_2]]", "honorific": "chị", "orders": []}}
        view = _identity_view(self.identity(match))
        # The host fills identifiers into tool calls itself: the model sees who, not how found.
        self.assertEqual(view, {"status": "resolved", "customer_ref": "C007", "reason": "resolved",
                                "customer": {"name": "[[NAME_2]]", "honorific": "chị"}})

    def test_a_shared_number_keeps_every_match_whole(self):
        a = {"customer_ref": "C007", "identifiers": {"phone_ref": "[[PHONE_1]]"}, "customer_data": {}}
        b = {"customer_ref": "C008", "identifiers": {"phone_ref": "[[PHONE_1]]"}, "customer_data": {}}
        view = _identity_view(self.identity(a, b, status="ambiguous"))
        self.assertEqual(view["matches"], [a, b])


class BriefTests(unittest.TestCase):
    def test_an_agreeing_next_action_is_said_once(self):
        shown = prompt_brief({"pending_task": "Tiếp nối", "suggested_next_action": "Tiếp nối",
                              "_budget_meta": {}})
        self.assertEqual(shown, {"pending_task": "Tiếp nối"})

    def test_a_different_next_action_stays(self):
        shown = prompt_brief({"pending_task": None, "suggested_next_action": "Hỏi nhu cầu"})
        self.assertEqual(shown["suggested_next_action"], "Hỏi nhu cầu")


class WorkingViewTests(unittest.TestCase):
    """While the customer's words are in the history, working memory does not repeat them."""

    def state(self):
        slot = {"name": "room_area_m2", "scope": "session:self", "value": 30,
                "status": "stated", "evidence": ["30m2"], "source_turn_id": "t1"}
        return {"working_slots": {"session:self/room_area_m2": slot},
                "cart": [{"sku": "SKU-AP-X", "qty": 1}], "turn_id": "t1"}

    def test_the_prompt_view_keeps_only_what_the_host_holds(self):
        from ecommerce_callcenter_agent.agent.working import working_projection

        view = working_projection(self.state(), full=False)
        self.assertNotIn("stated", view)
        self.assertEqual(view["must_not_ask_open"], ["room_area_m2"])
        self.assertEqual(view["cart"], [{"sku": "SKU-AP-X", "qty": 1}])

    def test_a_cut_history_gets_the_whole_of_it(self):
        from ecommerce_callcenter_agent.agent.working import working_projection

        self.assertEqual(working_projection(self.state())["stated"], {"room_area_m2": 30})


if __name__ == "__main__":
    unittest.main()
