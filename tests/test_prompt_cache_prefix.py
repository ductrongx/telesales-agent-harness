"""The request must keep a stable prefix from turn to turn so the provider's prompt cache hits.

The provider caches an exact prefix. Anything that changes near the start of the request --
an exemplar block right after the system prompt, or the oldest history block being shaved off
every turn -- throws away the cache for everything behind it.
"""
import unittest

from ecommerce_callcenter_agent.agent.budget import (
    DROP_CHUNK_BLOCKS, blocks, build_context, count_tokens,
)
from ecommerce_callcenter_agent.agent.nodes.orchestrator import _insert_before_data_block
from ecommerce_callcenter_agent.agent.request import DATA_BLOCK_HEADER
from ecommerce_callcenter_agent.prompts.chat import CHAT_SYSTEM_PROMPT
from tests.test_context_budget import ai, conversation, human


def _dicts():
    return [{"role": "system", "content": "SYSTEM"},
            {"role": "user", "content": "xin chào"},
            {"role": "assistant", "content": "dạ"},
            {"role": "system", "content": DATA_BLOCK_HEADER + "{}"}]


class SystemPromptIsStaticTests(unittest.TestCase):
    def test_the_system_prompt_is_a_constant_string(self):
        self.assertIsInstance(CHAT_SYSTEM_PROMPT, str)
        # A placeholder left unformatted would also be a sign that someone started to
        # interpolate per-turn data into the one block every request begins with.
        self.assertNotIn("{customer", CHAT_SYSTEM_PROMPT)
        self.assertNotIn("{date", CHAT_SYSTEM_PROMPT)


class ExemplarPositionTests(unittest.TestCase):
    def test_the_exemplar_goes_right_before_the_data_block(self):
        messages = _dicts()
        _insert_before_data_block(messages, {"role": "system", "content": "EXEMPLAR"})
        self.assertEqual([m["content"] for m in messages][-2:],
                         ["EXEMPLAR", DATA_BLOCK_HEADER + "{}"])
        # The history in front of it is untouched, so the prefix stays identical.
        self.assertEqual([m["content"] for m in messages][:3], ["SYSTEM", "xin chào", "dạ"])

    def test_without_a_data_block_the_exemplar_is_appended(self):
        messages = _dicts()[:3]
        _insert_before_data_block(messages, {"role": "system", "content": "EXEMPLAR"})
        self.assertEqual(messages[-1]["content"], "EXEMPLAR")

    def test_a_different_exemplar_each_turn_leaves_the_prefix_unchanged(self):
        turn1, turn2 = _dicts(), _dicts()
        _insert_before_data_block(turn1, {"role": "system", "content": "EXEMPLAR A"})
        _insert_before_data_block(turn2, {"role": "system", "content": "EXEMPLAR B"})
        self.assertEqual(turn1[:3], turn2[:3])


class DropInChunksTests(unittest.TestCase):
    STATE = {"call_date": "2026-10-15", "turn_id": "tnow", "cart": [], "quote_snapshot": None}

    def _plan(self, pairs, budget):
        messages = conversation(pairs) + [human("Câu đang trả lời", turn="tnow", mid="hnow")]
        return build_context(messages, self.STATE, budget=budget), messages

    def test_blocks_are_dropped_in_multiples_of_the_chunk(self):
        _, messages = self._plan(20, 10 ** 9)
        budget = count_tokens([{"role": "user", "content": "x"}]) + 1500
        plan, _ = self._plan(20, budget)
        self.assertTrue(plan.trimmed, "the test needs a history that does not fit")
        dropped_blocks = len(blocks(messages)) - len(blocks(plan.messages))
        self.assertEqual(dropped_blocks % DROP_CHUNK_BLOCKS, 0)

    def test_the_start_of_the_history_holds_still_across_nearby_turns(self):
        budget = 3000
        first = {m.id for m in self._plan(20, budget)[0].messages[:1]}
        second = {m.id for m in self._plan(21, budget)[0].messages[:1]}
        third = {m.id for m in self._plan(22, budget)[0].messages[:1]}
        # One-block-at-a-time trimming would change the first message every turn.
        self.assertTrue(first == second or second == third,
                        f"history head moved every turn: {first} {second} {third}")

    def test_the_protected_tail_is_never_dropped_even_when_a_chunk_would_reach_it(self):
        plan, _ = self._plan(6, 1)  # impossible budget: shed everything that may go
        ids = [m.id for m in plan.messages]
        self.assertIn("hnow", ids)
        self.assertTrue(plan.over_budget)

    def test_an_unneeded_trim_changes_nothing(self):
        plan, messages = self._plan(2, 10 ** 9)
        self.assertEqual(plan.trimmed, [])
        self.assertEqual(len(plan.messages), len(messages))


if __name__ == "__main__":
    unittest.main()
