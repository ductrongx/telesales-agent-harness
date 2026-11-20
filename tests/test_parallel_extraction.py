"""SUDO_PERCEIVE=parallel: rules before the graph, the model's reading beside it, merged at W1."""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent import streaming
from ecommerce_callcenter_agent.agent.contracts import AgentRequest, Entity, PerceptionResult
from ecommerce_callcenter_agent.agent.memory import MemoryServices, merge_extraction
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.settled import settled
from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore
from tests.memory.e2e.test_journey_runtime import CALL_A, CUSTOMER, Commerce, PHONE

MESSAGE = "Chị cần máy lọc cho phòng 25 mét vuông, ngân sách tầm 5 triệu, để chị hỏi chồng đã nhé"
#: Only the model reads this one: no rule recognises a reason for hesitating.
BLOCKER = {"name": "blocker", "value": "can hoi chong", "source_turn_id": "t1",
           "source_text": "hỏi chồng", "polarity": "assert"}


class Model:
    """Perception answers from ``extractor``; the orchestrator answers plainly."""

    def __init__(self, *, delay=0.0, entities=(), error=None):
        self.delay, self.entities, self.error = delay, list(entities), error
        self.perception_calls = 0
        self.answer_calls = 0

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            self.perception_calls += 1
            await asyncio.sleep(self.delay)
            if self.error:
                raise self.error
            payload = {"intent": "tu_van", "entities": self.entities, "uncertainties": [],
                       "draft_rejections": []}
            return ModelResponse(choices=[{"message": {
                "role": "assistant", "content": json.dumps(payload, ensure_ascii=False)}}])
        self.answer_calls += 1
        return ModelResponse(choices=[{"message": {
            "role": "assistant", "content": "Dạ em đã ghi nhận nhu cầu của chị ạ."}}])


def request(turn="t1"):
    return AgentRequest(session_id="par", turn_id=turn, message=MESSAGE, channel="hotline",
                        call_date=CALL_A, identifiers={"phone": PHONE})


class ParallelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = SqliteMemoryStore(Path(self._tmp.name) / "m.sqlite3")
        self.addCleanup(self.store.close)
        self.store.migrate()
        self.services = MemoryServices(store=self.store)
        env = patch.dict("os.environ", {"SUDO_PERCEIVE": "parallel", "SUDO_EXTRACT_WAIT_S": "0.5",
                                        streaming.STREAM_ENV: "0"})
        env.start()
        self.addCleanup(env.stop)

    def runtime(self, model):
        return settled(AgentRuntime(model, crm_client=Commerce(), memory=self.services,
                                    turn_timeout=60))

    def keys(self):
        view = self.services.recall_engine(CALL_A).profile_view(CUSTOMER)
        return {fact.btc_export_key for fact in view.facts}

    async def ready_time(self, model):
        runtime, started = self.runtime(model), time.perf_counter()
        ready = None
        async for event in runtime.run_stream(request()):
            if event["type"] == "reply_ready":
                ready = time.perf_counter() - started
        return ready

    async def test_a_slow_extractor_does_not_delay_the_reply(self):
        fast = await self.ready_time(Model(delay=0.0, entities=[BLOCKER]))
        slow = await self.ready_time(Model(delay=1.0, entities=[BLOCKER]))
        # The reply is ready before the model's reading is: the wait comes afterwards.
        self.assertLess(slow, fast + 0.5, (fast, slow))

    async def test_a_reading_that_arrives_in_time_is_written_to_memory(self):
        runtime = self.runtime(Model(delay=0.05, entities=[BLOCKER]))
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertIn("blocker", self.keys())

    async def test_a_late_reading_is_left_out_but_what_the_rules_read_is_kept(self):
        model = Model(delay=3.0, entities=[BLOCKER])
        runtime = self.runtime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        keys = self.keys()
        self.assertNotIn("blocker", keys)               # only the model reads this one
        self.assertIn("budget_vnd", keys)               # the rules read this one themselves

    async def test_a_late_reading_is_traced(self):
        trace = Path(self._tmp.name) / "capture.jsonl"
        with patch.dict("os.environ", {"SUDO_CAPTURE_TRACE": str(trace)}):
            await self.runtime(Model(delay=3.0, entities=[BLOCKER])).run(request())
        self.assertIn("timeout_or_error", trace.read_text(encoding="utf-8")
                      if trace.exists() else "")

    async def test_an_extractor_that_raises_does_not_fail_the_turn(self):
        runtime = self.runtime(Model(error=RuntimeError("provider down")))
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertIn("budget_vnd", self.keys())

    async def test_the_extractor_runs_beside_the_graph_not_before_it(self):
        model = Model(delay=0.0, entities=[BLOCKER])
        await self.runtime(model).run(request())
        self.assertEqual(model.perception_calls, 1)
        self.assertEqual(model.answer_calls, 1)

    async def test_with_the_flag_false_the_model_still_perceives_before_the_graph(self):
        with patch.dict("os.environ", {"SUDO_PERCEIVE": "false"}):
            model = Model(delay=0.0, entities=[BLOCKER])
            await self.runtime(model).run(request())
        self.assertEqual(model.perception_calls, 1)

    def test_the_flag_unset_means_parallel_and_false_means_llm(self):
        import os
        from ecommerce_callcenter_agent.agent import runtime as runtime_module

        with patch.dict("os.environ", {}):
            os.environ.pop("SUDO_PERCEIVE", None)
            self.assertEqual(runtime_module._perceive_mode(), "parallel")
        for off in ("false", "FALSE", "0", "off", "no", "llm"):
            with patch.dict("os.environ", {"SUDO_PERCEIVE": off}):
                self.assertEqual(runtime_module._perceive_mode(), "llm", off)
        for on in ("", "true", "1", "parallel"):
            with patch.dict("os.environ", {"SUDO_PERCEIVE": on}):
                self.assertEqual(runtime_module._perceive_mode(), "parallel", on)

    async def test_an_unknown_mode_falls_back_to_the_model(self):
        from ecommerce_callcenter_agent.agent import runtime as runtime_module

        with patch.dict("os.environ", {"SUDO_PERCEIVE": "turbo"}):
            self.assertEqual(runtime_module._perceive_mode(), "llm")


def entity(name, value, text, turn="t1"):
    return Entity(name=name, value=value, source_turn_id=turn, source_text=text)


def result(*entities, intent="rules", uncertainties=()):
    return PerceptionResult(intent=intent, entities=list(entities),
                            uncertainties=list(uncertainties))


class MergeTests(unittest.TestCase):
    def test_the_rules_win_on_a_hard_entity(self):
        merged = merge_extraction(
            result(entity("budget_vnd", 4500000, "4 triệu rưỡi")),
            result(entity("budget_vnd", 5000000, "năm triệu"), intent="tu_van"))
        self.assertEqual([e.value for e in merged.entities if e.name == "budget_vnd"], [4500000])
        self.assertEqual(merged.intent, "tu_van")

    def test_the_model_adds_what_the_rules_did_not_read(self):
        merged = merge_extraction(
            result(entity("budget_vnd", 4500000, "4 triệu rưỡi")),
            result(entity("room_area_m2", 25, "phòng 25 mét")))
        self.assertEqual({e.name for e in merged.entities}, {"budget_vnd", "room_area_m2"})

    def test_a_hard_entity_from_another_turn_is_not_blocked(self):
        merged = merge_extraction(
            result(entity("size", "M", "size M", turn="t1")),
            result(entity("size", "L", "size L", turn="t2")))
        self.assertEqual(sorted(e.value for e in merged.entities), ["L", "M"])

    def test_a_duplicate_is_not_added_twice_and_uncertainties_are_joined(self):
        same = entity("room_area_m2", 25, "phòng 25 mét")
        merged = merge_extraction(result(same, uncertainties=["a"]),
                                  result(same, uncertainties=["a", "b"]))
        self.assertEqual(len(merged.entities), 1)
        self.assertEqual(merged.uncertainties, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
