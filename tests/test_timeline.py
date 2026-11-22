"""agent/timeline.py: one turn's model and tool calls, timed, read back from the runtime."""
import unittest

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent import timeline
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime


class TimelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_streamed_turn_records_its_model_call(self):
        from tests.test_runtime_stream import StreamingModel, pieces, request

        runtime = AgentRuntime(StreamingModel(pieces("Dạ em chào chị ạ. Em hỗ trợ được gì ạ?")),
                               turn_timeout=30)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        await runtime.flush_memory("stream")
        calls = [s for s in runtime.turn_timeline("stream") if s["kind"] == "llm"]
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["stream"])
        self.assertIsNotNone(calls[0]["first_content_ms"])
        self.assertLessEqual(calls[0]["first_content_ms"], calls[0]["ms"])
        self.assertTrue(all(s["ms"] >= 0 and s["at_ms"] >= 0 for s in calls))

    async def test_each_turn_starts_a_new_timeline(self):
        from tests.test_runtime_stream import StreamingModel, pieces, request

        runtime = AgentRuntime(StreamingModel(pieces("Dạ có ạ."), pieces("Dạ vâng ạ.")),
                               turn_timeout=30)
        await runtime.run(request("t1"))
        await runtime.run(request("t2", "Cảm ơn em"))
        await runtime.flush_memory("stream")
        self.assertEqual(len([s for s in runtime.turn_timeline("stream") if s["kind"] == "llm"]), 1)

    def test_recording_outside_a_turn_does_nothing(self):
        import contextvars
        import time

        def outside():
            timeline.record("tool", began=time.perf_counter(), name="x")
            return timeline.now_ms()
        self.assertIsNone(contextvars.Context().run(outside))

    def test_usage_fields_read_the_cached_tokens(self):
        response = ModelResponse(choices=[{"message": {"role": "assistant", "content": "x"}}],
                                 usage={"prompt_tokens": 1000, "completion_tokens": 5,
                                        "prompt_tokens_details": {"cached_tokens": 800}})
        self.assertEqual(timeline.usage_fields(response),
                         {"prompt_tokens": 1000, "cached_tokens": 800, "completion_tokens": 5})


if __name__ == "__main__":
    unittest.main()
