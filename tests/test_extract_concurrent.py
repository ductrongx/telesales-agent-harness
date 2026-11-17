"""The model's extraction runs beside the graph instead of in front of it."""
import asyncio
import json
import os
import time
import unittest
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.context import SessionTrust
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.perception.audio_text import prepare_audio_text

DELAY = 1.0


class SlowBoth:
    """Extraction and the orchestrator each take DELAY seconds; extraction can be made to fail."""

    def __init__(self, *, extraction_fails=False):
        self.extraction_fails = extraction_fails
        self.extractions = 0

    async def acompletion(self, *, messages, **kwargs):
        await asyncio.sleep(DELAY)
        if kwargs.get("response_format"):
            self.extractions += 1
            if self.extraction_fails:
                raise RuntimeError("extraction down")
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "tu_van_may_loc", "entities": [], "uncertainties": []})}}])
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": "Dạ em chào chị ạ."}}])


def request(text="Chào em, chị cần tư vấn máy lọc", session="ec"):
    return AgentRequest(session_id=session, turn_id="t1", message=text, channel="web_chat",
                        call_date="2026-10-20", identifiers={})


async def timed(flag, client):
    runtime = AgentRuntime(client)
    with patch.dict(os.environ, {"SUDO_EXTRACT_CONCURRENT": flag}):
        started = time.perf_counter()
        response = await runtime.run(request())
        elapsed = time.perf_counter() - started
    return runtime, response, elapsed


class ExtractConcurrentTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_turn_takes_the_longer_of_the_two_not_their_sum(self):
        _, response, together = await timed("1", SlowBoth())
        self.assertEqual(response.status, "completed", response.error)
        _, _, in_series = await timed("0", SlowBoth())
        self.assertLess(together, in_series - 0.5)
        self.assertLess(together, 1.9 * DELAY)

    async def test_the_models_extraction_replaces_the_rules_before_the_turn_ends(self):
        runtime, response, _ = await timed("1", SlowBoth())
        self.assertEqual(response.status, "completed", response.error)
        state = await runtime.session_state("ec")
        self.assertEqual(state["perception"]["intent"], "tu_van_may_loc")
        self.assertEqual(runtime.last_turn_stats[("ec", "t1")]["extract"], "merged")

    async def test_a_failing_extraction_leaves_the_turn_on_the_rules_alone(self):
        client = SlowBoth(extraction_fails=True)
        runtime, response, _ = await timed("1", client)
        self.assertEqual(response.status, "completed", response.error)
        self.assertEqual(runtime.last_turn_stats[("ec", "t1")]["extract"], "merged_degraded")
        state = await runtime.session_state("ec")
        self.assertEqual(state["perception"]["intent"], "unknown")

    async def test_an_extraction_that_comes_too_late_is_given_up_on_inside_the_budget(self):
        class Late(SlowBoth):
            async def acompletion(self, *, messages, **kwargs):
                if kwargs.get("response_format"):
                    await asyncio.sleep(30)
                return await super().acompletion(messages=messages, **kwargs)

        runtime = AgentRuntime(Late(), turn_timeout=4)
        with patch.dict(os.environ, {"SUDO_EXTRACT_CONCURRENT": "1"}):
            started = time.perf_counter()
            response = await runtime.run(request())
            elapsed = time.perf_counter() - started
        self.assertEqual(response.status, "completed", response.error)
        self.assertTrue(runtime.last_turn_stats[("ec", "t1")]["extract"].startswith("rules_only"))
        self.assertLess(elapsed, 4.0)

    async def test_with_the_switch_off_nothing_runs_beside_the_graph(self):
        runtime, _, _ = await timed("0", SlowBoth())
        self.assertNotIn("extract", runtime.last_turn_stats[("ec", "t1")])
        state = await runtime.session_state("ec")
        self.assertEqual(state["perception"]["intent"], "tu_van_may_loc")


class VaultTests(unittest.TestCase):
    def test_masking_the_same_words_twice_gives_the_same_tokens(self):
        """Both extractions share one vault: the second must not see different tokens."""
        vault = SessionTrust().vault
        text = "Số điện thoại của chị là không chín tám năm không không ba bảy không ba"
        first = prepare_audio_text(text, vault, "2026-10-20")
        second = prepare_audio_text(text, vault, "2026-10-20")
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
