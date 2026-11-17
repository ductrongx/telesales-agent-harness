"""Warm-up loads what the first turn would pay for, and never stops the start."""
import unittest

from ecommerce_callcenter_agent.agent.warmup import warm_up


class _Result:
    def __init__(self, ok):
        self.ok = ok


class _Rag:
    def __init__(self, ok=True, error=None):
        self.ok, self.error, self.calls = ok, error, []

    async def call_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments, kwargs))
        if self.error:
            raise self.error
        return _Result(self.ok)


class _Llm:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def acompletion(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return object()


class WarmUpTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_services_are_called_and_timed(self):
        rag, llm = _Rag(), _Llm()
        report = await warm_up(rag, llm, "fast")
        self.assertEqual(rag.calls[0][0], "policy_search")
        self.assertEqual(llm.calls[0]["model"], "fast")
        self.assertTrue(report["rag_ok"])
        self.assertIn("rag_s", report)
        self.assertIn("llm_s", report)

    async def test_a_failing_rag_does_not_raise(self):
        report = await warm_up(_Rag(error=RuntimeError("down")), _Llm(), "fast")
        self.assertEqual(report["rag_error"], "RuntimeError")
        self.assertNotIn("rag_ok", report)
        self.assertIn("llm_s", report)

    async def test_a_failing_llm_does_not_raise(self):
        report = await warm_up(_Rag(), _Llm(error=TimeoutError()), "fast")
        self.assertEqual(report["llm_error"], "TimeoutError")
        self.assertTrue(report["rag_ok"])


if __name__ == "__main__":
    unittest.main()
