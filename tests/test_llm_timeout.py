"""One model request never waits longer than the client's own limit."""
import asyncio
import time
import unittest

from ecommerce_callcenter_agent.llm import client as llm_client


class _SlowRouter:
    async def acompletion(self, **kwargs):
        await asyncio.sleep(10)


class _FastRouter:
    async def acompletion(self, **kwargs):
        return "answer"


def _client(router):
    client = llm_client.LLMClient.__new__(llm_client.LLMClient)
    client._router = router
    return client


class RequestTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_request_that_never_answers_is_cut(self):
        self.addCleanup(setattr, llm_client, "REQUEST_TIMEOUT_S", llm_client.REQUEST_TIMEOUT_S)
        llm_client.REQUEST_TIMEOUT_S = 0.5
        started = time.perf_counter()
        with self.assertRaises(TimeoutError):
            await _client(_SlowRouter()).acompletion(
                model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertLess(time.perf_counter() - started, 2)

    async def test_a_normal_request_is_unchanged(self):
        response = await _client(_FastRouter()).acompletion(
            model="fast", messages=[{"role": "user", "content": "x"}])
        self.assertEqual(response, "answer")


if __name__ == "__main__":
    unittest.main()
