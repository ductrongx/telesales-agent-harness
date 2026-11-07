"""Capability routing, context lifetimes, and ownership boundaries."""
import json
import unittest

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from tests.test_agent_loop import Model, call, request
from tests.test_identity import CRMFixture


CONFIG = {"configurable": {"thread_id": "loop"}}


class EmptyPolicySearch:
    def __init__(self):
        self.calls = []

    def search_policy(self, query, *, context, top_k, access_context):
        self.calls.append(query)
        return SearchResult("no_result")


class OrchestrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_handoff_is_paired_and_does_not_transfer_owner(self):
        model = Model(call("route_handoff", {"reason": "Khách cần nhân viên"}), "Chưa chuyển được.")
        runtime = AgentRuntime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.stop_reason, "tool_error")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["owner"], "agent")
        self.assertEqual(state["handoff"]["status"], "failed")
        history = model.requests[-1]["messages"]
        issued = [c["id"] for m in history for c in m.get("tool_calls", [])]
        paired = [m["tool_call_id"] for m in history if m["role"] == "tool"]
        self.assertEqual(issued, paired)
        self.assertFalse(json.loads(next(m["content"] for m in history if m["role"] == "tool"))["ok"])
        self.assertEqual(state["handoff"]["reason"], "not_configured")
        self.assertIsNone(state["handoff"]["ticket_ref"])

    async def test_mixed_control_batch_has_no_partial_side_effects(self):
        batch = call("route_handoff", {"reason": "help"})
        batch["tool_calls"].extend(call("catalog_search", {"query": "SKU"})["tool_calls"])
        model = Model(batch, "Tôi cần xử lý lần lượt.")
        runtime = AgentRuntime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.tool_calls, [])
        errors = [json.loads(m["content"]) for m in model.requests[-1]["messages"] if m["role"] == "tool"]
        self.assertEqual([e["error"]["code"] for e in errors], ["invalid_control_batch"] * 2)

    async def test_control_routes_share_loop_budget(self):
        model = Model(*[call("route_retrieval", {"reason": "refresh"}) for _ in range(5)])
        runtime = AgentRuntime(model)
        response = await runtime.run(request())
        self.assertEqual(response.stop_reason, "loop_limit")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["orchestration"]["tool_rounds"], 4)
        self.assertEqual(model.requests[-1]["tool_choice"], "none")

    async def test_identity_is_not_requeried_when_inputs_unchanged(self):
        crm = CRMFixture({"found": True, "ambiguous": False, "customer_id": "customer-1", "name": "Khách"})
        model = Model("Lượt một.", "Lượt hai.")
        runtime = AgentRuntime(model, crm_client=crm)
        first = request().model_copy(update={"identifiers": {"phone": "0901234567"}})
        self.assertEqual((await runtime.run(first)).identity_status, "resolved")
        second = first.model_copy(update={"turn_id": "two"})
        self.assertEqual((await runtime.run(second)).identity_status, "resolved")
        self.assertEqual(len(crm.calls), 1)
        self.assertEqual(len(model.requests), 2)

    async def test_explicit_refresh_uses_policy_api_and_drops_unresolved_private_context(self):
        model = Model("Lượt một.", call("route_retrieval", {"reason": "context"}), "Đã làm mới.")
        search = EmptyPolicySearch()
        runtime = AgentRuntime(model, policy_search=search)
        self.assertEqual((await runtime.run(request())).status, "completed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        retrieval = state["retrieval_context"]
        retrieval = {**retrieval, "profile": {
            "data": {"preference": "existing"}, "customer_ref": "customer-1", "version": 3}}
        await runtime.graph.aupdate_state(CONFIG, {"retrieval_context": retrieval}, as_node="orchestrator")
        response = await runtime.run(request("two"))
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.stop_reason, "final")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertEqual(state["retrieval_context"]["profile"]["data"], {})
        self.assertIsNone(state["retrieval_context"]["profile"]["customer_ref"])
        self.assertEqual(state["retrieval_context"]["policy"]["refreshed_for_turn_id"], "two")
        self.assertEqual(state["retrieval_context"]["status"]["policy_status"], "no_result")
        self.assertIsNone(state["retrieval_context"]["episodic"]["snapshot_scope"])
        observation = next(m for m in reversed(model.requests[-1]["messages"]) if m["role"] == "tool")
        self.assertEqual(json.loads(observation["content"])["data"]["status"], "no_result")
        self.assertTrue(json.loads(observation["content"])["ok"])
        self.assertEqual(len(search.calls), 3)




if __name__ == "__main__":
    unittest.main()
