"""A transfer carries what the customer already confirmed and which earlier calls it continues.

BTC's handoff schema has ``facts_confirmed`` (so the person taking over does not ask again)
and ``history_refs`` (provenance). Neither is something only the model can write, so the
host fills them when the model did not; a first-time caller has neither and is not refused.
"""
import unittest

from ecommerce_callcenter_agent.agent.nodes.tool import _complete_brief

MODEL_BRIEF = {
    "escalation_reason": "Khách hỏi câu ngoài tài liệu",
    "conversation_summary": "Khách hỏi lại điều đã hỏi lần trước.",
    "open_questions": ["Câu hỏi còn mở"],
    "next_action": "Gọi lại khách",
    "product_advised": "SKU-X",
    "price_quoted_vnd": 1000,
}


def state(call_brief=None, retrieval_context=None):
    return {"call_date": "2026-10-20", "messages": [], "call_brief": call_brief or {},
            "retrieval_context": retrieval_context or {}, "tool_calls": [],
            "orchestration": {"tool_outcomes": []}}


class HandoffBriefHistoryTests(unittest.TestCase):
    def test_stated_and_confirmed_facts_are_carried_but_not_disputed_ones(self):
        brief, missing = _complete_brief(state({
            "profile_facts": {
                "room_area_m2": {"value": 25, "confirmation": "confirmed"},
                "budget_vnd": {"value": 3000000, "confirmation": "stated"},
                "pet": {"value": "cho", "confirmation": "inferred"},
                "color": {"value": "XAM", "confirmation": "confirmed", "status": "disputed"},
            },
            "history_refs": ["S1"]}), MODEL_BRIEF)
        self.assertEqual(missing, [])
        self.assertEqual(brief["facts_confirmed"], {"room_area_m2": 25, "budget_vnd": 3000000})
        self.assertEqual(brief["history_refs"], ["S1"])

    def test_first_time_caller_gets_empty_values_and_is_not_refused(self):
        brief, missing = _complete_brief(state(), MODEL_BRIEF)
        self.assertEqual(missing, [])
        self.assertEqual(brief["facts_confirmed"], {})
        self.assertEqual(brief["history_refs"], [])

    def test_values_the_model_wrote_are_kept(self):
        written = {**MODEL_BRIEF, "history_refs": ["X"], "facts_confirmed": {"a": 1}}
        brief, _ = _complete_brief(state({
            "profile_facts": {"b": {"value": 2, "confirmation": "confirmed"}},
            "history_refs": ["S1"]}), written)
        self.assertEqual(brief["history_refs"], ["X"])
        self.assertEqual(brief["facts_confirmed"], {"a": 1})

    def test_history_comes_from_the_episodes_when_the_brief_has_no_refs(self):
        context = {"episodic": {"items": [{"session_id": "S2"}, {"session_id": "S1"}]}}
        brief, _ = _complete_brief(state(retrieval_context=context), MODEL_BRIEF)
        self.assertEqual(brief["history_refs"], ["S2", "S1"])

    def test_history_falls_back_to_the_last_session(self):
        brief, _ = _complete_brief(state({"last_session": {"session_id": "S9"}}), MODEL_BRIEF)
        self.assertEqual(brief["history_refs"], ["S9"])


if __name__ == "__main__":
    unittest.main()
