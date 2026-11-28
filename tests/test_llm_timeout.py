"""One model attempt never waits longer than the client's own limit, and a stalled attempt
is retried once on the alias's fallback deployment."""
import asyncio
import time
import unittest

from ecommerce_callcenter_agent.llm import client as llm_client


class _Router:
    """Stalls on the aliases in ``stalls``, answers with the alias name on the others."""

    def __init__(self, *stalls):
        self.stalls, self.calls = set(stalls), []

    async def acompletion(self, *, model, **kwargs):
        self.calls.append(model)
        if model in self.stalls:
            await asyncio.sleep(10)
        return f"answer from {model}"


def _client(router, fallback=None):
    client = llm_client.LLMClient.__new__(llm_client.LLMClient)
    client._router = router
    client._stall_fallback = fallback or {}
    client.attempted_aliases = []
    return client


class AttemptTimeoutTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(setattr, llm_client, "ATTEMPT_TIMEOUT_S", llm_client.ATTEMPT_TIMEOUT_S)
        llm_client.ATTEMPT_TIMEOUT_S = 0.3

    async def test_a_stalled_attempt_is_retried_on_the_fallback(self):
        router = _Router("fast")
        client = _client(router, {"fast": "fast-fallback-openai"})
        started = time.perf_counter()
        response = await client.acompletion(
            model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertEqual(response, "answer from fast-fallback-openai")
        self.assertEqual(router.calls, ["fast", "fast-fallback-openai"])
        self.assertEqual(client.attempted_aliases, ["fast", "fast-fallback-openai"])
        self.assertLess(time.perf_counter() - started, 2)

    async def test_without_a_fallback_the_stall_is_cut_and_raised(self):
        started = time.perf_counter()
        with self.assertRaises(TimeoutError):
            await _client(_Router("fast")).acompletion(
                model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertLess(time.perf_counter() - started, 2)

    async def test_stalled_fallbacks_continue_through_configured_chain(self):
        router = _Router("fast", "fast-fallback-2", "fast-fallback-3")
        with self.assertRaises(TimeoutError):
            await _client(router, {
                "fast": "fast-fallback-2",
                "fast-fallback-2": "fast-fallback-3",
            }).acompletion(
                model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertEqual(router.calls, ["fast", "fast-fallback-2", "fast-fallback-3"])

    async def test_a_normal_request_is_unchanged(self):
        router = _Router()
        response = await _client(router, {"fast": "fast-fallback-openai"}).acompletion(
            model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertEqual(response, "answer from fast")
        self.assertEqual(router.calls, ["fast"])


class HardTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_deadline_holds_when_the_call_is_slow_to_cancel(self):
        async def slow_to_cancel():
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                await asyncio.sleep(1.0)    # a provider read that ignores the cancel a while
                raise

        started = time.perf_counter()
        with self.assertRaises(TimeoutError):
            await llm_client.hard_timeout(slow_to_cancel(), 0.2)
        self.assertLess(time.perf_counter() - started, 0.6)

    async def test_an_answer_in_time_is_returned(self):
        async def quick():
            return 7
        self.assertEqual(await llm_client.hard_timeout(quick(), 1), 7)


class LimitTests(unittest.TestCase):
    def test_two_attempts_fit_in_the_turn_limit_the_runner_uses(self):
        from ecommerce_callcenter_agent.evaluation.runner import RunConfig

        self.assertLess(2 * llm_client.ATTEMPT_TIMEOUT_S, RunConfig.turn_timeout)


if __name__ == "__main__":
    unittest.main()
