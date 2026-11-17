"""A turn records how many model calls it took and why it was rewritten."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient, request

ROOT = Path(__file__).resolve().parents[1]


class TurnStatsTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_direct_answer_is_one_round(self):
        runtime = AgentRuntime(ScriptedClient("Dạ em chào chị ạ."))
        await runtime.run(request("Chào em"))
        stats = runtime.last_turn_stats[("default", "turn-1")]
        self.assertEqual(stats["llm_rounds"], 1)
        self.assertNotIn("rewrites", stats)

    async def test_a_rewrite_is_counted_with_its_reason(self):
        runtime = AgentRuntime(ScriptedClient(
            "Dạ theo dữ liệu nội bộ của hệ thống thì được ạ.", "Dạ theo chính sách của shop thì được ạ."))
        await runtime.run(request("Đổi trả được không em?"))
        stats = runtime.last_turn_stats[("default", "turn-1")]
        self.assertEqual(stats["llm_rounds"], 2)
        self.assertEqual(stats["rewrites"][0]["codes"], ["internal_words"])
        self.assertIn("hệ thống", stats["rewrites"][0]["draft"])

    async def test_the_stats_dict_does_not_grow_without_limit(self):
        runtime = AgentRuntime(ScriptedClient(*["Dạ ạ."] * 6))
        with patch("ecommerce_callcenter_agent.agent.runtime.STATS_KEPT", 3):
            for index in range(6):
                await runtime.run(request("Chào em", session_id=f"s{index}"))
        self.assertEqual(len(runtime.last_turn_stats), 3)
        self.assertIn(("s5", "turn-1"), runtime.last_turn_stats)
        self.assertNotIn(("s0", "turn-1"), runtime.last_turn_stats)


class SummaryTests(unittest.TestCase):
    def test_the_summary_reports_rounds_and_reasons(self):
        spec = importlib.util.spec_from_file_location(
            "turn_stats_summary", ROOT / "scripts" / "eval" / "turn_stats_summary.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = "\n".join(module.summarize([
            {"llm_rounds": 1, "total_ms": 4000},
            {"llm_rounds": 4, "total_ms": 15000,
             "rewrites": [{"codes": ["redundant_question"], "draft": "x"}]},
        ]))
        self.assertIn("Lượt: 2", text)
        self.assertIn("redundant_question=1", text)
        self.assertIn("Lượt có viết lại: 1", text)


if __name__ == "__main__":
    unittest.main()
