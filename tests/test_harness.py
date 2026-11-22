"""Session-history behavior of the minimal text chat graph."""
import asyncio
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, PerceptionResult
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.rag.schemas import SearchResult


#: A ceiling for one turn of the mocked runtime, not a speed assertion: a turn takes ~3 s
#: on a loaded machine, and 2 s made these tests fail under a full-suite run.
WAIT_S = 20


class ScriptedClient:
    def __init__(self, *results):
        self.results = iter(results)
        self.histories = []
        self.extractions = []

    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            self.extractions.append(deepcopy(messages))
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "general_inquiry", "entities": [], "uncertainties": [],
            })}}])
        self.histories.append(deepcopy(messages))
        result = next(self.results)
        if isinstance(result, Exception):
            raise result
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": result}}])


class BlockingClient(ScriptedClient):
    """Hold the first call so concurrent runtime submissions are deterministic."""

    def __init__(self, *results):
        super().__init__(*results)
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls_started = 0

    async def acompletion(self, **kwargs):
        if kwargs.get("response_format"):
            return await super().acompletion(**kwargs)
        self.calls_started += 1
        if self.calls_started == 1:
            self.started.set()
            await self.release.wait()
        return await super().acompletion(**kwargs)


def request(message, session_id="default", turn_id="turn-1"):
    return AgentRequest(
        session_id=session_id, turn_id=turn_id, message=message,
        channel="web_chat", call_date="2026-10-20", identifiers={},
    )


class ChatRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        search = patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       new=lambda *args, **kwargs: SearchResult("no_result"))
        search.start()
        self.addCleanup(search.stop)

    async def test_perception_only_does_not_commit_or_replay_an_agent_turn(self):
        client = ScriptedClient("first reply", "full reply")
        runtime = AgentRuntime(client)
        await runtime.run(request("earlier conversation"))
        before = deepcopy(await runtime.session_state("default"))
        standalone = request("Số của tôi 0912345678", turn_id="turn-2")

        result = await runtime.run(standalone, perceive_only=True)

        self.assertIsInstance(result, PerceptionResult)
        self.assertEqual(await runtime.session_state("default"), before)
        self.assertEqual(len(client.histories), 1)
        extraction = json.loads(client.extractions[-1][-1]["content"])
        self.assertEqual(extraction["text"], "Số của tôi [[PHONE_1]]")
        self.assertNotIn("0912345678", repr(client.extractions[-1]))
        self.assertNotIn("earlier conversation", repr(client.extractions[-1]))

        response = await runtime.run(standalone)
        self.assertEqual(response.reply, "full reply")
        self.assertEqual(await runtime.run(standalone), response)
        self.assertEqual(len(client.extractions), 3)

    async def test_perception_only_model_failure_reports_degradation_without_changing_session(self):
        class FailingPerceptionClient(ScriptedClient):
            async def acompletion(self, **kwargs):
                if kwargs.get("response_format"):
                    raise ValueError("invalid extraction")
                return await super().acompletion(**kwargs)

        runtime = AgentRuntime(FailingPerceptionClient())
        result = await runtime.run(request("hello"), perceive_only=True)
        self.assertEqual(result.intent, "unknown")
        self.assertEqual(result.entities, [])
        self.assertTrue(any("model/JSON failure" in note for note in result.uncertainties))
        self.assertEqual(await runtime.session_state("default"), {})

    async def test_perception_only_timeout_does_not_leave_an_agent_turn(self):
        class SlowPerceptionClient(ScriptedClient):
            async def acompletion(self, **kwargs):
                await asyncio.Event().wait()

        runtime = AgentRuntime(SlowPerceptionClient(), turn_timeout=0.01)
        with self.assertRaises(TimeoutError):
            await runtime.run(request("hello"), perceive_only=True)
        self.assertEqual(await runtime.session_state("default"), {})

    async def test_history_survives_turns_without_crossing_sessions(self):
        client = ScriptedClient("first reply", "second reply", "other reply", "continued")
        runtime = AgentRuntime(client)
        await runtime.run(request("first message", session_id="a"))
        await runtime.run(request("second message", session_id="a", turn_id="turn-2"))
        await runtime.run(request("other message", session_id="b"))
        response = await runtime.run(request("continue", session_id="a", turn_id="turn-3"))
        self.assertEqual(response.reply, "continued")
        self.assertEqual(response.status, "completed")
        second_history = [(m["role"], m["content"]) for m in client.histories[1] if m["role"] != "system"]
        self.assertEqual(second_history, [
            ("user", "first message"), ("assistant", "first reply"), ("user", "second message"),
        ])
        other_history = [m["content"] for m in client.histories[2] if m["role"] != "system"]
        self.assertEqual(other_history, ["other message"])
        self.assertNotIn("other message", [m["content"] for m in client.histories[3]])

    async def test_trusted_continuation_reuses_customer_history_without_empty_input(self):
        client = ScriptedClient("first reply", "final reply")
        runtime = AgentRuntime(client)
        await runtime.run(request("Vâng, em xác nhận đặt hàng"))

        response = await runtime.continue_session(
            "default", "trusted-final", "2026-10-20")

        self.assertEqual(response.reply, "final reply")
        self.assertEqual(response.status, "completed")
        state = await runtime.session_state("default")
        human_messages = [message for message in state["messages"] if message.type == "human"]
        self.assertEqual([message.content for message in human_messages],
                         ["Vâng, em xác nhận đặt hàng"])
        self.assertEqual(len(client.extractions), 1)
        self.assertEqual(len(client.histories), 2)
        history = client.histories[-1]
        self.assertIn("Vâng, em xác nhận đặt hàng",
                      [message["content"] for message in history if message["role"] == "user"])
        replay = await runtime.continue_session("default", "trusted-final", "2026-10-20")
        self.assertEqual(replay, response)
        self.assertEqual(len(client.histories), 2)

    async def test_trusted_continuation_requires_existing_matching_session_date(self):
        runtime = AgentRuntime(ScriptedClient())
        with self.assertRaisesRegex(ValueError, "without a checkpoint"):
            await runtime.continue_session("missing", "final", "2026-10-20")


    async def test_staff_owned_final_continuation_does_not_add_empty_customer_message(self):
        runtime = AgentRuntime(ScriptedClient("first reply"))
        await runtime.run(request("Genuine confirmation"))
        await runtime.set_owner("default", "staff")

        response = await runtime.continue_session(
            "default", "trusted-final", "2026-10-20")

        state = await runtime.session_state("default")
        self.assertEqual(response.status, "staff_owned")
        self.assertEqual(
            [message.content for message in state["messages"] if message.type == "human"],
            ["Genuine confirmation"],
        )
    async def test_failed_turn_does_not_leave_unanswered_input_in_history(self):

        client = ScriptedClient("first reply", RuntimeError("private provider token"), "recovered")
        runtime = AgentRuntime(client)
        await runtime.run(request("first message"))
        response = await runtime.run(request("failed message", turn_id="turn-2"))
        self.assertEqual(response.status, "failed")
        self.assertIsNone(response.reply)
        self.assertEqual(response.stop_reason, "error")
        self.assertNotIn("private provider token", response.model_dump_json())
        state = (await runtime.graph.aget_state({"configurable": {"thread_id": "default"}})).values
        self.assertIsNone(state["final_response"])
        duplicate = await runtime.run(request("failed message", turn_id="turn-2"))
        self.assertEqual(duplicate, response)
        await runtime.run(request("retry message", turn_id="turn-3"))
        history = [m["content"] for m in client.histories[-1] if m["role"] != "system"]
        self.assertEqual(history, ["first message", "first reply", "retry message"])
        duplicate = await runtime.run(request("failed message", turn_id="turn-2"))
        self.assertEqual(duplicate, response)
        self.assertEqual(len(client.histories), 3)
    async def test_trusted_continuation_validates_nonblank_host_ids(self):
        runtime = AgentRuntime(ScriptedClient())
        with self.assertRaises(ValueError):
            await runtime.continue_session("", "final", "2026-10-20")
        with self.assertRaises(ValueError):
            await runtime.continue_session("session", "", "2026-10-20")

    async def test_duplicate_replays_original_response_after_a_later_turn(self):
        client = ScriptedClient("first reply", "later reply")
        runtime = AgentRuntime(client)
        original = request("first message")
        response = await runtime.run(original)
        duplicate = await runtime.run(original)
        await runtime.run(request("later message", turn_id="turn-2"))
        replay = await runtime.run(original)
        self.assertEqual(duplicate, response)
        self.assertEqual(replay, response)
        self.assertEqual(len(client.histories), 2)

    async def test_reused_turn_id_rejects_changed_payload_without_replacing_result(self):
        client = ScriptedClient("first reply")
        runtime = AgentRuntime(client)
        original = request("first message")
        response = await runtime.run(original)
        for change in (
            {"message": "different message"},
            {"channel": "zalo_oa"},
            {"call_date": "2026-10-21"},
            {"identifiers": {"fb_id": "test-user"}},
        ):
            with self.subTest(change=change):
                conflict = await runtime.run(original.model_copy(update=change))
                self.assertEqual(conflict.status, "failed")
                self.assertIsNone(conflict.reply)
                self.assertEqual(conflict.error.code, "turn_conflict")
                self.assertEqual(conflict.tool_calls, [])
        self.assertEqual(await runtime.run(original), response)
        self.assertEqual(len(client.histories), 1)

    async def test_identifier_key_order_does_not_make_an_identical_turn_conflict(self):
        client = ScriptedClient("first reply")
        runtime = AgentRuntime(client)
        original = request("public message").model_copy(update={
            "identifiers": {"fb_id": "test-fb", "zalo_id": "test-zalo"},
        })
        reordered = original.model_copy(update={
            "identifiers": {"zalo_id": "test-zalo", "fb_id": "test-fb"},
        })
        response = await runtime.run(original)
        self.assertEqual(await runtime.run(reordered), response)
        self.assertEqual(len(client.histories), 1)

    async def test_concurrent_duplicate_waits_and_does_not_call_model_twice(self):
        client = BlockingClient("first reply")
        runtime = AgentRuntime(client)
        original = request("first message")
        first = asyncio.create_task(runtime.run(original))
        await asyncio.wait_for(client.started.wait(), timeout=WAIT_S)
        submitted = asyncio.Event()

        async def submit_duplicate():
            submitted.set()
            return await runtime.run(original)

        duplicate = asyncio.create_task(submit_duplicate())
        await asyncio.wait_for(submitted.wait(), timeout=WAIT_S)
        calls_before_release = client.calls_started
        client.release.set()
        responses = await asyncio.wait_for(asyncio.gather(first, duplicate), timeout=WAIT_S)
        self.assertEqual(calls_before_release, 1)
        self.assertEqual(responses[0].status, "completed")
        self.assertEqual(responses[0], responses[1])
        self.assertEqual(client.calls_started, 1)

    async def test_failed_turn_finishes_rollback_before_next_turn_in_same_session(self):
        client = BlockingClient(RuntimeError("provider failed"), "successful reply")
        runtime = AgentRuntime(client)
        failed_request = request("failing message")
        failing = asyncio.create_task(runtime.run(failed_request))
        await asyncio.wait_for(client.started.wait(), timeout=WAIT_S)
        submitted = asyncio.Event()

        async def submit_next():
            submitted.set()
            return await runtime.run(request("successful message", turn_id="turn-2"))

        succeeding = asyncio.create_task(submit_next())
        await asyncio.wait_for(submitted.wait(), timeout=WAIT_S)
        calls_before_release = client.calls_started
        client.release.set()
        failure, success = await asyncio.wait_for(asyncio.gather(failing, succeeding), timeout=WAIT_S)
        self.assertEqual(calls_before_release, 1)
        self.assertEqual(failure.status, "failed")
        self.assertEqual(success.reply, "successful reply")
        snapshot = await runtime.graph.aget_state({"configurable": {"thread_id": "default"}})
        self.assertEqual([m.content for m in snapshot.values["messages"]],
                         ["successful message", "successful reply"])
        self.assertEqual(await runtime.run(failed_request), failure)
        self.assertEqual(client.calls_started, 2)

    async def test_another_session_can_finish_while_first_session_is_blocked(self):
        client = BlockingClient("other reply", "first reply")
        runtime = AgentRuntime(client)
        first = asyncio.create_task(runtime.run(request("first message", session_id="a")))
        await asyncio.wait_for(client.started.wait(), timeout=WAIT_S)
        try:
            other = await asyncio.wait_for(
                runtime.run(request("other message", session_id="b")), timeout=WAIT_S,
            )
        finally:
            client.release.set()
        first_response = await asyncio.wait_for(first, timeout=WAIT_S)
        self.assertEqual(other.reply, "other reply")
        self.assertEqual(first_response.reply, "first reply")


if __name__ == "__main__":
    unittest.main()
