"""Real LangGraph wiring, reducers, private context, owner gates and rollback."""
import asyncio
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from langchain_core.messages import AIMessage
from litellm import ModelResponse

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from tests.test_identity import CRMFixture
from tests.test_harness import ScriptedClient, BlockingClient, request
from ecommerce_callcenter_agent.rag.schemas import SearchResult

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
                             "source_text": "SKU-AP-X", "polarity": "assert"}]
            return ModelResponse(choices=[{"message": {"role": "assistant", "content": json.dumps({
                "intent": "inquiry", "entities": entities, "uncertainties": [],
            })}}])
        return await super().acompletion(messages=messages, **kwargs)


class PipelineIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # These cases exercise identity/privacy, not local embedding models or policy ranking.
        search = patch("ecommerce_callcenter_agent.rag.selected.search_rag",
                       new=lambda *args, **kwargs: SearchResult("no_result"))
        search.start()
        self.addCleanup(search.stop)
        # These cases are about the model reading the turn before the graph (SUDO_PERCEIVE=llm).
        mode = patch.dict("os.environ", {"SUDO_PERCEIVE": "llm"})
        mode.start()
        self.addCleanup(mode.stop)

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
        first = await runtime.run(request("Tôi cần tìm sản phẩm"))
        second = await runtime.run(request("mẫu đó thế nào?", turn_id="turn-2"))
        self.assertEqual((first.status, second.status), ("completed", "completed"))
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(len(state["messages"]), 4)
        self.assertEqual(state["perception"]["entities"][0]["source_turn_id"], "turn-1")
        self.assertEqual(len(client.extractions), 2)

    async def resolved_runtime(self, client):
        crm = CRMFixture({"found": True, "ambiguous": False, "customer_id": "fixture-customer",
                          "identities": {"fb_id": "fixture-id"}})
        runtime = AgentRuntime(client, crm_client=crm)
        original = request("Tư vấn cho tôi").model_copy(update={"identifiers": {"fb_id": "fixture-id"}})
        result = await runtime.run(original)
        self.assertEqual(result.identity_status, "resolved")
        await runtime.graph.aupdate_state(CONFIG, {
            "messages": [AIMessage(content="PRIVATE_PROFILE_MARKER", id="private-record",
                additional_kwargs={"turn_id": "turn-1", "visibility": "private"})],
            "retrieval_context": {
                "policy": {"items": [{"policy": "PUBLIC_POLICY_MARKER"}], "sources": ["policy"],
                    "refreshed_for_turn_id": "turn-1"},
                "episodic": {"items": [{"fact": "PRIVATE_MEMORY_MARKER"}], "sources": ["episode"],
                    "snapshot_scope": {"session_id": "default", "customer_ref": "fixture-customer"}},
                "profile": {"data": {"marker": "PRIVATE_PROFILE_MARKER"},
                    "customer_ref": "fixture-customer", "version": 1}},
            "profile_update": {"patch": {"marker": "PRIVATE_PROFILE_MARKER"},
                "source_turn_id": "turn-1", "status": "pending"},
            # The brief is this caller's memory, compacted; a new speaker keeps none of it.
            "call_brief": {"available": True, "identity_status": "resolved",
                           "profile_facts": {"marker": "PRIVATE_BRIEF_MARKER"}},
            "confirmed_slots": {"private:size": {"value": "PRIVATE_SLOT_MARKER", "source_turn_id": "turn-1"},
                                "public:catalog": {"value": "SKU-AP-X", "source_turn_id": "turn-1"}},
            "pending_items": [{"id": "p1", "kind": "private", "subject_ref": "private:customer",
                "question": "PRIVATE_PENDING_MARKER", "proposed_value": None, "source_turn_id": "turn-1"}],
        }, as_node="orchestrator")
        return runtime, crm, original

    async def test_switch_person_purges_private_context_before_both_model_calls(self):
        client = ScriptedClient("first reply", "Tư vấn công khai")
        runtime, _, _ = await self.resolved_runtime(client)
        result = await runtime.run(request("Tôi là người khác, cần hỏi sản phẩm", turn_id="turn-2"))
        self.assertNotEqual(result.identity_status, "resolved")
        self.assertEqual(result.status, "completed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["retrieval_context"]["episodic"]["items"], [])
        self.assertEqual(state["retrieval_context"]["profile"]["data"], {})
        self.assertIsNone(state["profile_update"])
        # Purged, then rebuilt by the brief node for the new speaker: present but
        # withholding, which is not the same as the previous caller's brief surviving.
        self.assertFalse(state["call_brief"]["available"])
        self.assertEqual(set(state["confirmed_slots"]), {"public:catalog"})
        combined = repr(client.extractions[-1]) + repr(client.histories[-1]) + repr(state)
        for marker in ("PRIVATE_PROFILE_MARKER", "PRIVATE_MEMORY_MARKER", "PRIVATE_BRIEF_MARKER",
                       "PRIVATE_SLOT_MARKER", "PRIVATE_PENDING_MARKER"):
            self.assertNotIn(marker, combined)

    async def test_identity_reused_without_extra_crm_lookup(self):
        client = ScriptedClient("first", "second", "third")
        runtime, crm, _ = await self.resolved_runtime(client)
        await runtime.run(request("Hỏi thêm", turn_id="turn-2"))
        await runtime.run(request("Hỏi tiếp", turn_id="turn-3"))
        self.assertEqual(len(crm.calls), 1)
        self.assertEqual((await runtime.graph.aget_state(CONFIG)).values["identity"]["status"], "resolved")

    async def test_private_retrieval_context_persists_across_normal_turns(self):
        runtime, _, _ = await self.resolved_runtime(ScriptedClient("first", "second"))
        before = (await runtime.graph.aget_state(CONFIG)).values
        await runtime.run(request("Hỏi tiếp", turn_id="turn-2"))
        after = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(after["retrieval_context"]["profile"], before["retrieval_context"]["profile"])
        self.assertEqual(after["retrieval_context"]["episodic"], before["retrieval_context"]["episodic"])
        self.assertEqual(after["retrieval_context"]["policy"], before["retrieval_context"]["policy"])
        self.assertEqual(after["identity"]["input_revision"], before["identity"]["input_revision"])
        self.assertEqual(after["identity"]["checked_revision"], after["identity"]["input_revision"])
        self.assertEqual(after["orchestration"]["tool_rounds"], 0)

    async def test_failed_turn_after_person_switch_does_not_restore_old_private_data(self):
        client = ScriptedClient("first", RuntimeError("private provider error"), "recovered")
        runtime, _, _ = await self.resolved_runtime(client)
        failed = await runtime.run(request("Tôi là người khác", turn_id="turn-2"))
        self.assertEqual(failed.status, "failed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertNotEqual(state["identity"]["status"], "resolved")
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


    async def test_first_lookup_hint_does_not_discard_existing_public_need(self):
        client = ScriptedClient("first", "second")
        runtime = AgentRuntime(client)
        await runtime.run(request("Tôi cần sản phẩm cho phòng 25m2"))
        followup = request("Thông tin liên hệ của tôi", turn_id="turn-2").model_copy(
            update={"identifiers": {"fb_id": "fixture-id"}})
        result = await runtime.run(followup)
        self.assertEqual(result.status, "completed")
        self.assertIn("Tôi cần sản phẩm cho phòng 25m2", repr(client.histories[-1]))

    async def test_ambiguous_crm_matches_are_masked_in_state_and_planner(self):
        phone = "0" + "7" * 9
        candidates = [
            {"customer_id": "customer-a", "name": "CRM_PERSON_ALPHA",
             "sessions": [{"summary": "CRM_PERSON_ALPHA đã hỏi sản phẩm"}], "orders": []},
            {"customer_id": "customer-b", "name": "CRM_PERSON_BETA",
             "sessions": [], "orders": []},
        ]
        crm = CRMFixture({"found": True, "ambiguous": True, "candidates": candidates})
        client = ScriptedClient("Bạn vui lòng cho em thêm thông tin để phân biệt.", "Mình tiếp tục tư vấn.")
        runtime = AgentRuntime(client, crm_client=crm)
        first = request("Tôi muốn tiếp tục tư vấn").model_copy(
            update={"identifiers": {"phone": phone}})
        result = await runtime.run(first)
        self.assertEqual(result.identity_status, "ambiguous")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["identity"]["input_revision"], 1)
        self.assertEqual(state["identity"]["checked_revision"], 1)
        self.assertIsNone(state["identity"]["customer_ref"])
        self.assertEqual([item["customer_ref"] for item in state["identity"]["matches"]],
                         ["customer-a", "customer-b"])
        self.assertEqual(state["identity"]["reason"], "multiple_candidates")
        model_data = json.loads(client.histories[-1][-1]["content"].split("\n", 1)[1])
        self.assertEqual(model_data["identity"]["matches"], state["identity"]["matches"])
        for raw in (phone, "CRM_PERSON_ALPHA", "CRM_PERSON_BETA"):
            self.assertNotIn(raw, repr(state))
            self.assertNotIn(raw, repr(client.histories))
        await runtime.run(request("Tư vấn sản phẩm trước nhé", turn_id="turn-2"))
        self.assertEqual(len(crm.calls), 1)

    async def test_new_channel_identifier_narrows_shared_phone(self):
        phone = "0" + "8" * 9
        shared = {"found": True, "ambiguous": True, "candidates": [
            {"customer_id": "customer-a"}, {"customer_id": "customer-b"}]}
        selected = {"found": True, "customer_id": "customer-b",
                    "phone": phone, "identities": {"fb_id": "channel-id"}}
        crm = CRMFixture([shared, shared, selected])
        runtime = AgentRuntime(ScriptedClient("Hỏi thêm.", "Tiếp tục."), crm_client=crm)
        first = request("Tư vấn giúp tôi").model_copy(update={"identifiers": {"phone": phone}})
        self.assertEqual((await runtime.run(first)).identity_status, "ambiguous")
        second = request("Tôi cung cấp thêm định danh", turn_id="turn-2").model_copy(
            update={"identifiers": {"fb_id": "channel-id"}})
        self.assertEqual((await runtime.run(second)).identity_status, "resolved")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["identity"]["customer_ref"], "customer-b")
        self.assertEqual(set(state["identity"]["identifiers"]), {"phone_ref", "fb_id_ref"})
        self.assertEqual(state["identity"]["input_revision"], 2)
        self.assertEqual(state["identity"]["checked_revision"], 2)

    async def test_failed_lookup_keeps_input_revision_and_retries_before_marking_checked(self):
        crm = CRMFixture([
            RuntimeError("CRM unavailable"),
            {"found": True, "customer_id": "customer-a",
             "identities": {"fb_id": "lookup-id"}},
        ])
        runtime = AgentRuntime(ScriptedClient("Chưa tra được.", "Đã tìm thấy."), crm_client=crm)
        first = request("Tư vấn giúp tôi").model_copy(
            update={"identifiers": {"fb_id": "lookup-id"}})
        self.assertEqual((await runtime.run(first)).identity_status, "error")
        failed_identity = (await runtime.graph.aget_state(CONFIG)).values["identity"]
        self.assertEqual(failed_identity["input_revision"], 1)
        self.assertIsNone(failed_identity["checked_revision"])
        self.assertEqual((await runtime.run(request("Tra lại giúp tôi", turn_id="turn-2"))).identity_status,
                         "resolved")
        recovered_identity = (await runtime.graph.aget_state(CONFIG)).values["identity"]
        self.assertEqual(recovered_identity["input_revision"], 1)
        self.assertEqual(recovered_identity["checked_revision"], 1)
        self.assertEqual(recovered_identity["customer_ref"], "customer-a")
