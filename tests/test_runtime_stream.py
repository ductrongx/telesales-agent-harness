"""run_stream: sentences reach the customer as they complete, each past the guards first."""
import json
import unittest
from unittest.mock import patch

from litellm import ModelResponse, ModelResponseStream
from litellm.types.utils import (
    ChatCompletionDeltaToolCall, Delta, Function, StreamingChoices,
)

from ecommerce_callcenter_agent.agent import streaming
from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.memory.e2e.test_journey_runtime import Commerce

PRICED_SENTENCE = "Dạ máy này giá 4.890.000đ ạ."


def text_chunk(text):
    return ModelResponseStream(id="s1", model="gpt-4.1-mini", choices=[StreamingChoices(
        index=0, delta=Delta(role="assistant", content=text))])


def tool_chunk(name, arguments):
    return ModelResponseStream(id="s1", model="gpt-4.1-mini", choices=[StreamingChoices(
        index=0, delta=Delta(role="assistant", content=None, tool_calls=[
            ChatCompletionDeltaToolCall(id="call_1", type="function", index=0,
                                        function=Function(name=name, arguments=arguments))]))])


def pieces(text, size=7):
    return [text_chunk(text[i:i + size]) for i in range(0, len(text), size)]


async def aiter(chunks):
    for chunk in chunks:
        yield chunk


class StreamingModel:
    """Perception answers plainly; each orchestrator call takes the next scripted step.

    A step is a list of chunks (streamed when asked) or a string (a plain reply, used by the
    rewrite call that follows a cancelled stream).
    """

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "product_inquiry", "entities": [], "uncertainties": []})}}])
        self.calls.append({"stream": bool(kwargs.get("stream")), "messages": messages})
        step = self.steps.pop(0)
        if isinstance(step, str):
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": step}}])
        if kwargs.get("stream"):
            return aiter(step)
        text = "".join(c.choices[0].delta.content or "" for c in step)
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": text}}])


def request(turn="t1", message="Máy lọc không khí này giá bao nhiêu em?"):
    return AgentRequest(session_id="stream", turn_id=turn, message=message,
                        channel="hotline", call_date="2026-10-15", identifiers={})


async def collect(runtime, req):
    return [event async for event in runtime.run_stream(req)]


class RuntimeStreamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch.dict("os.environ", {streaming.STREAM_ENV: "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def runtime(self, model, **kwargs):
        return AgentRuntime(model, turn_timeout=30, **kwargs)

    async def test_three_good_sentences_stream_then_ready_then_final(self):
        text = "Dạ em chào chị ạ. Máy này chạy êm lắm ạ. Chị cần em tư vấn thêm gì không ạ?"
        model = StreamingModel(pieces(text))
        events = await collect(self.runtime(model), request())
        kinds = [e["type"] for e in events]
        sentences = [e["text"] for e in events if e["type"] == "sentence"]
        self.assertGreaterEqual(len(sentences), 3)
        self.assertEqual(kinds[0], "first_token")
        self.assertEqual(kinds[-1], "final")
        self.assertLess(max(i for i, k in enumerate(kinds) if k == "sentence"),
                        kinds.index("reply_ready"))
        final = events[-1]["response"]
        self.assertEqual(final.status, "completed")
        self.assertEqual(final.reply, " ".join(sentences))
        self.assertEqual(len(model.calls), 1)
        self.assertTrue(model.calls[0]["stream"])

    async def test_a_bad_first_sentence_sends_nothing_and_the_old_rewrite_runs(self):
        model = StreamingModel(
            pieces(PRICED_SENTENCE + " Chị cần gì thêm ạ?"),
            "Dạ em kiểm tra lại giá rồi báo chị ngay ạ. Chị cần gì thêm không ạ?")
        events = await collect(self.runtime(model), request())
        self.assertEqual([e for e in events if e["type"] == "sentence"], [])
        self.assertEqual(len(model.calls), 2)
        self.assertNotIn("4.890.000", events[-1]["response"].reply)

    async def test_a_bad_second_sentence_is_replaced_and_the_rest_is_dropped(self):
        model = StreamingModel(pieces(
            "Dạ em chào chị ạ. " + PRICED_SENTENCE + " Chị cần gì thêm không ạ?"))
        events = await collect(self.runtime(model), request())
        sentences = [e["text"] for e in events if e["type"] == "sentence"]
        self.assertEqual(sentences[0], "Dạ em chào chị ạ.")
        self.assertEqual(sentences[1], streaming.SAFE_LINES["price_claim"])
        self.assertEqual(len(sentences), 2)                       # the third was never sent
        self.assertEqual(len(model.calls), 1)                     # and the model was not asked again
        self.assertEqual(events[-1]["response"].reply, " ".join(sentences))

    async def test_a_tool_call_in_the_stream_sends_no_sentence_and_runs_the_tool(self):
        commerce = Commerce()
        model = StreamingModel(
            [tool_chunk("pricing_get_quote", json.dumps({"sku": "SKU-AP-X", "on": "2026-10-15"}))],
            pieces("Dạ giá máy này là 4.890.000đ ạ."))
        events = await collect(self.runtime(model, crm_client=commerce), request())
        kinds = [e["type"] for e in events]
        self.assertEqual(commerce.priced[0]["sku"], "SKU-AP-X")
        # The first orchestrator pass called a tool and said nothing; the second answered.
        self.assertEqual(sum(1 for k in kinds if k == "sentence"), 1)
        self.assertEqual(events[-1]["response"].status, "completed")
        self.assertIn("4.890.000đ", events[-1]["response"].reply)

    async def test_with_the_flag_off_run_is_the_old_path_and_never_streams(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "0"}):
            model = StreamingModel("Dạ em chào chị ạ.")
            response = await self.runtime(model).run(request())
        self.assertEqual(response.reply, "Dạ em chào chị ạ.")
        self.assertFalse(model.calls[0]["stream"])

    async def test_run_stream_with_the_flag_off_still_works_without_sentences(self):
        with patch.dict("os.environ", {streaming.STREAM_ENV: "0"}):
            model = StreamingModel("Dạ em chào chị ạ.")
            events = await collect(self.runtime(model), request())
        self.assertEqual([e["type"] for e in events], ["reply_ready", "final"])
        self.assertEqual(events[-1]["response"].reply, "Dạ em chào chị ạ.")

    async def test_a_failing_turn_ends_in_a_failed_final_event(self):
        class Boom:
            async def acompletion(self, **kwargs):
                raise RuntimeError("provider down")

        events = await collect(self.runtime(Boom()), request())
        self.assertEqual(events[-1]["response"].status, "failed")


if __name__ == "__main__":
    unittest.main()
