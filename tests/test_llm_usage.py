"""UsageMeter counts the provider's cached prompt tokens next to the plain ones."""
import unittest
from types import SimpleNamespace

from ecommerce_callcenter_agent.llm.usage import UsageMeter


def response(prompt_tokens, completion_tokens, details=None, model="gpt-test"):
    usage = SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
    if details is not None:
        usage.prompt_tokens_details = details
    return SimpleNamespace(usage=usage, model=model)


class UsageMeterCachedTokensTest(unittest.TestCase):
    def test_dict_details_are_counted(self):
        meter = UsageMeter()
        meter.record(response(2000, 100, {"cached_tokens": 1536}))
        snapshot = meter.snapshot()
        self.assertEqual(snapshot["cached_input_tokens"], 1536)
        self.assertEqual(snapshot["cached_ratio"], 0.768)
        self.assertEqual(snapshot["by_model"]["gpt-test"]["cached_input_tokens"], 1536)

    def test_object_details_are_counted(self):
        meter = UsageMeter()
        meter.record(response(1000, 10, SimpleNamespace(cached_tokens=500)))
        self.assertEqual(meter.snapshot()["cached_input_tokens"], 500)

    def test_missing_details_count_as_zero(self):
        meter = UsageMeter()
        meter.record(response(1000, 10))
        snapshot = meter.snapshot()
        self.assertEqual(snapshot["cached_input_tokens"], 0)
        self.assertEqual(snapshot["cached_ratio"], 0.0)
        self.assertEqual(snapshot["input_tokens"], 1000)

    def test_none_cached_tokens_count_as_zero(self):
        meter = UsageMeter()
        meter.record(response(1000, 10, {"cached_tokens": None}))
        self.assertEqual(meter.snapshot()["cached_input_tokens"], 0)

    def test_empty_meter_has_zero_ratio(self):
        self.assertEqual(UsageMeter().snapshot()["cached_ratio"], 0.0)

    def test_totals_accumulate_across_calls(self):
        meter = UsageMeter()
        meter.record(response(1000, 10, {"cached_tokens": 0}))
        meter.record(response(1000, 10, {"cached_tokens": 800}))
        snapshot = meter.snapshot()
        self.assertEqual(snapshot["input_tokens"], 2000)
        self.assertEqual(snapshot["cached_input_tokens"], 800)
        self.assertEqual(snapshot["cached_ratio"], 0.4)


if __name__ == "__main__":
    unittest.main()
