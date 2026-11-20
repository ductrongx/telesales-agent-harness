"""The comparison script's own logic, with a fake model (it is not run against a real one here)."""
import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path

from litellm import ModelResponse

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "compare_perceive_modes", ROOT / "scripts" / "dev" / "compare_perceive_modes.py")
module = importlib.util.module_from_spec(spec)
sys.modules["compare_perceive_modes"] = module
spec.loader.exec_module(module)


class FakeModel:
    """Reads the size the rules read, plus a room area they do not (it is not in the text)."""

    async def acompletion(self, *, messages, **kwargs):
        text = json.loads(messages[-1]["content"])["text"]
        entities = []
        if "size M" in text:
            entities.append({"name": "size", "value": "M", "source_turn_id": json.loads(
                messages[-1]["content"])["turn_id"], "source_text": "size M", "polarity": "assert"})
        payload = {"intent": "x", "entities": entities, "uncertainties": [], "draft_rejections": []}
        return ModelResponse(choices=[{"message": {"role": "assistant",
                                                   "content": json.dumps(payload)}}])


class LoadTurnsTests(unittest.TestCase):
    def test_every_sentence_carries_the_date_of_its_call(self):
        turns = module.load_turns(ROOT / "dataset" / "generated" / "test_set" / "public", 40)
        self.assertEqual(len(turns), 40)
        self.assertTrue(all(t["text"] and len(t["call_date"]) == 10 for t in turns))

    def test_a_later_call_is_dated_after_the_first(self):
        turns = module.load_turns(ROOT / "dataset" / "generated" / "test_set" / "public")
        by_call = {}
        for t in turns:
            by_call.setdefault((t["scenario"], t["call"]), t["call_date"])
        first = next(s for s, c in by_call if c == "call_2")
        self.assertGreater(by_call[(first, "call_2")], by_call[(first, "call_1")])


class CompareTests(unittest.TestCase):
    def test_counts_and_recall_per_entity(self):
        turns = [{"scenario": "S", "call": "call_1", "turn": 1, "text": "lấy size M nhé",
                  "channel": "web_chat", "call_date": "2026-10-15"}]
        report = asyncio.run(module.compare(turns, FakeModel(), "fast"))
        size = report["by_entity"]["size"]
        self.assertEqual((size["llm_count"], size["rules_count"], size["both"]), (1, 1, 1))
        self.assertEqual(size["rules_recall_vs_llm"], 1.0)
        self.assertFalse(size["below_threshold"])

    def test_the_render_lists_each_entity(self):
        report = {"by_entity": {"size": {"llm_count": 2, "rules_count": 1, "both": 1,
                                         "rules_recall_vs_llm": 0.5, "below_threshold": True}}}
        self.assertIn("LOW", module.render(report))


if __name__ == "__main__":
    unittest.main()
