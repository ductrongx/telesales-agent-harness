"""Real LangGraph wiring, reducers, private context, owner gates and rollback."""
import asyncio
import json
import unittest
from copy import deepcopy

from langchain_core.messages import AIMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_harness import ScriptedClient, BlockingClient, request
from tests.test_identity import CRMFixture, evidence

CONFIG = {"configurable": {"thread_id": "default"}}


class ReferenceClient(ScriptedClient):
    async def acompletion(self, *, messages, **kwargs):
        if kwargs.get("response_format"):
            self.extractions.append(deepcopy(messages))
            payload = json.loads(messages[-1]["content"])
            entities = []
            if "mẫu đó" in payload["text"]:
                source = next(m for m in payload["recent_context"] if "SKU-AP-X" in m["text"])
                entities = [{"name": "sku", "value": "SKU-AP-X", "source_turn_id": source["turn_id"],
                             "source_text": "SKU-AP-X"}]
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "inquiry", "entities": entities, "uncertainties": [],
            })}}])
        return await super().acompletion(messages=messages, **kwargs)


class PipelineIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_takeover_while_perceiving_stops_before_identity_and_planner(self):
        class HeldExtraction(ScriptedClient):
            def __init__(self):
                super().__init__()
                self.started, self.release = asyncio.Event(), asyncio.Event()

            async def acompletion(self, **kwargs):
                if kwargs.get("response_format"):
                    self.started.set()
                    await self.release.wait()
                return await super().acompletion(**kwargs)

        client = HeldExtraction()
        crm = CRMFixture()
        runtime = AgentRuntime(client, crm_client=crm)
        task = asyncio.create_task(runtime.run(request("hello")))
        await asyncio.wait_for(client.started.wait(), timeout=2)
        await runtime.set_owner("default", "staff-1")
        client.release.set()
        result = await asyncio.wait_for(task, timeout=2)
        self.assertEqual(result.status, "staff_owned")
        self.assertEqual(client.histories, [])
        self.assertEqual(crm.calls, [])

    async def test_two_turns_use_both_nodes_and_preserve_origin_without_duplicates(self):
        client = ReferenceClient("Có SKU-AP-X", "Mình đang nói SKU-AP-X")
        runtime = AgentRuntime(client)
        self.assertTrue({"perceive", "identity", "plan"} <= set(runtime.graph.nodes))
        first = await runtime.run(request("Tôi cần tìm sản phẩm"))
        second = await runtime.run(request("mẫu đó thế nào?", turn_id="turn-2"))
        self.assertEqual((first.status, second.status), ("completed", "completed"))
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(len(state["messages"]), 4)
        self.assertEqual(state["perception"]["entities"][0]["source_turn_id"], "turn-1")
        self.assertEqual(len(client.extractions), 2)

    async def verified_runtime(self, client):
        crm = CRMFixture({"found": True, "customer_id": "fixture-customer",
                          "identities": {"fb_id": "fixture-id"}})
        runtime = AgentRuntime(client, crm_client=crm)
        original = request("Tư vấn cho tôi").model_copy(update={"identifiers": {"fb_id": "fixture-id"}})
        result = await runtime.run(original, trusted_evidence=(evidence(session="default"),))
        self.assertEqual(result.identity_status, "verified")
        await runtime.graph.aupdate_state(CONFIG, {
            "messages": [AIMessage(content="PRIVATE_PROFILE_MARKER", id="private-record",
                additional_kwargs={"turn_id": "turn-1", "visibility": "private"})],
            "memory_context": {"query": "", "items": [{"fact": "PRIVATE_MEMORY_MARKER"}]},
            "conversation_summary": "PRIVATE_SUMMARY_MARKER",
            "confirmed_slots": {"private:size": {"value": "PRIVATE_SLOT_MARKER", "source_turn_id": "turn-1"},
                                "public:catalog": {"value": "SKU-AP-X", "source_turn_id": "turn-1"}},
            "pending_items": [{"id": "p1", "kind": "private", "subject_ref": "private:customer",
                "question": "PRIVATE_PENDING_MARKER", "proposed_value": None, "source_turn_id": "turn-1"}],
        }, as_node="plan")
        return runtime, crm, original

    async def test_switch_person_purges_private_context_before_both_model_calls(self):
        client = ScriptedClient("first reply", "Tư vấn công khai")
        runtime, _, _ = await self.verified_runtime(client)
        result = await runtime.run(request("Tôi là người khác, cần hỏi sản phẩm", turn_id="turn-2"))
        self.assertEqual(result.identity_status, "unverified")
        self.assertEqual(result.status, "completed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["memory_context"]["items"], [])
        self.assertEqual(state["conversation_summary"], "")
        self.assertEqual(set(state["confirmed_slots"]), {"public:catalog"})
        combined = repr(client.extractions[-1]) + repr(client.histories[-1]) + repr(state)
        for marker in ("PRIVATE_PROFILE_MARKER", "PRIVATE_MEMORY_MARKER", "PRIVATE_SUMMARY_MARKER",
                       "PRIVATE_SLOT_MARKER", "PRIVATE_PENDING_MARKER"):
            self.assertNotIn(marker, combined)

    async def test_trusted_identity_reused_without_extra_crm_lookup(self):
        client = ScriptedClient("first", "second", "third")
        runtime, crm, _ = await self.verified_runtime(client)
        await runtime.run(request("Hỏi thêm", turn_id="turn-2"))
        await runtime.run(request("Hỏi tiếp", turn_id="turn-3"))
        self.assertEqual(len(crm.calls), 1)
        self.assertEqual((await runtime.graph.aget_state(CONFIG)).values["identity_status"], "verified")

    async def test_explicit_evidence_revocation_clears_private_scope(self):
        client = ScriptedClient("first", "second")
        runtime, _, _ = await self.verified_runtime(client)
        result = await runtime.run(request("Hỏi tiếp", turn_id="turn-2"), trusted_evidence=())
        self.assertEqual(result.identity_status, "unverified")
        self.assertNotIn("PRIVATE_PROFILE_MARKER", repr(client.histories[-1]))

    async def test_failed_turn_after_revocation_does_not_restore_old_scope(self):
        client = ScriptedClient("first", RuntimeError("private provider error"), "recovered")
        runtime, _, _ = await self.verified_runtime(client)
        failed = await runtime.run(request("Tôi là người khác", turn_id="turn-2"))
        self.assertEqual(failed.status, "failed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["identity_status"], "unverified")
        self.assertNotIn("PRIVATE_PROFILE_MARKER", repr(state))
        self.assertEqual((await runtime.run(request("hỏi sản phẩm", turn_id="turn-3"))).status, "completed")

    async def test_phone_redacted_before_models_response_and_checkpoint(self):
        raw = "0" + "6" * 9
        client = ScriptedClient("Tôi đã nhận " + raw)
        runtime = AgentRuntime(client)
        result = await runtime.run(request("Số của tôi " + raw))
        self.assertEqual(result.status, "completed")
        for surface in (client.extractions, client.histories, result.model_dump(),
                        (await runtime.graph.aget_state(CONFIG)).values):
            self.assertNotIn(raw, repr(surface))

    async def test_staff_owner_skips_nodes_and_blocks_cached_ai_replay(self):
        client = ScriptedClient("first")
        runtime = AgentRuntime(client)
        original = request("hello")
        await runtime.run(original)
        await runtime.set_owner("default", "staff-1")
        self.assertEqual((await runtime.run(original)).status, "staff_owned")
        self.assertEqual((await runtime.run(request("staff message", turn_id="turn-2"))).status, "staff_owned")
        self.assertEqual((len(client.histories), len(client.extractions)), (1, 1))
        self.assertEqual((await runtime.graph.aget_state(CONFIG)).values["messages"][-1].content, "staff message")

    async def test_takeover_during_model_call_does_not_publish_stale_reply(self):
        client = BlockingClient("should not send")
        runtime = AgentRuntime(client)
        task = asyncio.create_task(runtime.run(request("hello")))
        await asyncio.wait_for(client.started.wait(), timeout=2)
        await runtime.set_owner("default", "staff-1")
        client.release.set()
        result = await task
        self.assertEqual(result.status, "staff_owned")
        self.assertNotIn("should not send", repr((await runtime.graph.aget_state(CONFIG)).values["messages"]))

    async def test_evidence_from_another_session_rejected_before_model(self):
        client = ScriptedClient()
        runtime = AgentRuntime(client)
        with self.assertRaises(ValueError):
            await runtime.run(request("hello"), trusted_evidence=(evidence(session="other"),))
        self.assertEqual(client.extractions, [])

    async def test_first_lookup_hint_does_not_discard_existing_public_need(self):
        client = ScriptedClient("first", "second")
        runtime = AgentRuntime(client)
        await runtime.run(request("Tôi cần sản phẩm cho phòng 25m2"))
        followup = request("Thông tin liên hệ của tôi", turn_id="turn-2").model_copy(
            update={"identifiers": {"fb_id": "fixture-id"}})
        result = await runtime.run(followup)
        self.assertEqual(result.status, "completed")
        self.assertIn("Tôi cần sản phẩm cho phòng 25m2", repr(client.histories[-1]))
