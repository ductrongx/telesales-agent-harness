"""policy_search has a time cap; past it the same question is answered from the BM25 index."""
import unittest

from ecommerce_callcenter_agent.agent.nodes.tool import _policy_fallback
from ecommerce_callcenter_agent.guardrails.action import T_POLICY_S, T_READ_S
from ecommerce_callcenter_agent.tools.mcp_client import ToolFailure, ToolResult

ARGS = {"query": "phí giao hàng ngoại thành", "call_date": "2026-10-15", "scope": "general",
        "source_query": "Giao về huyện thì có mất phí ship không em?"}


def timed_out():
    return ToolResult(business_name="policy.search", mcp_name="policy_search", arguments=ARGS,
                      status="error", duration_ms=2500, model_safe=True,
                      error=ToolFailure(kind="timeout", code="tool_timeout", message="timeout"))


class PolicyTimeoutTests(unittest.TestCase):
    def test_the_cap_is_above_a_normal_search_and_below_a_stall(self):
        # A loaded dense search answers in 0.2-0.6 s; one stall was measured at 28 s.
        self.assertGreater(T_POLICY_S, 0.6)
        self.assertLess(T_POLICY_S, 5)
        self.assertGreaterEqual(T_POLICY_S, T_READ_S)

    def test_a_timed_out_search_is_answered_from_bm25_in_the_same_shape(self):
        result = _policy_fallback("policy_search", ARGS, timed_out(), "c1")
        self.assertTrue(result.ok)
        self.assertEqual(result.data["fallback"], "bm25_after_timeout")
        self.assertEqual(result.data["model"], "linked")
        self.assertIn(result.data["status"], {"ok", "no_result", "refused", "insufficient_context"})
        for key in ("status", "reason", "missing_context", "items"):
            self.assertIn(key, result.data)
        if result.data["items"]:
            self.assertEqual(set(result.data["items"][0]),
                             {"chunk_id", "title", "content", "source", "version", "score"})

    def test_a_fallback_that_cannot_run_keeps_the_honest_failure(self):
        failure = timed_out()
        broken = {**ARGS, "call_date": "not-a-date"}
        self.assertIs(_policy_fallback("policy_search", broken, failure, "c1"), failure)


if __name__ == "__main__":
    unittest.main()
