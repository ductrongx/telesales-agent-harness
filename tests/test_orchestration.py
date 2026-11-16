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

    async def test_mixed_control_batch_has_no_partial_side_effects(self):
        batch = call("route_identity", {"reason": "help"})
        batch["tool_calls"].extend(call("catalog_search", {"query": "SKU"})["tool_calls"])
        model = Model(batch, "Tôi cần xử lý lần lượt.")
        runtime = AgentRuntime(model)
        response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        self.assertEqual(response.tool_calls, [])
        errors = [json.loads(m["content"]) for m in model.requests[-1]["messages"] if m["role"] == "tool"]
        self.assertEqual([e["error"]["code"] for e in errors], ["invalid_control_batch"] * 2)

    async def test_control_routes_share_loop_budget(self):
        model = Model(*[call("route_identity", {"reason": "refresh"}) for _ in range(5)])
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

    async def test_each_turn_refreshes_policy_and_drops_unresolved_private_context(self):
        """Policy is code-routed once per turn; the model has no way to ask for a refresh.

        The private groups are the other half of the contract: a turn that ends unresolved
        must not inherit a profile that a previous one left in the checkpoint.
        """
        model = Model("Lượt một.", "Đã làm mới.")
        search = EmptyPolicySearch()
        runtime = AgentRuntime(model, policy_search=search)
        self.assertEqual((await runtime.run(request())).status, "completed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        retrieval = {**state["retrieval_context"], "profile": {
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
        self.assertEqual(len(search.calls), 2)

    async def test_the_brief_is_built_in_the_graph_and_checkpointed(self):
        """It is a node now, not something each prompt recomposes.

        The node runs on the edge out of retrieval, which is the earliest point the groups
        it composes exist. Checkpointing the result is what lets the turn be audited after
        the fact for what the model was told about this customer.
        """
        model = Model("Dạ em tư vấn cho chị ạ.")
        runtime = AgentRuntime(model)
        self.assertEqual((await runtime.run(request())).status, "completed")
        state = (await runtime.graph.aget_state(CONFIG)).values
        self.assertIn("call_brief", state)
        # Nobody was identified, so the brief withholds customer memory rather than
        # reporting an empty one.
        self.assertFalse(state["call_brief"]["available"])
        app_data = json.loads([m["content"] for m in model.requests[-1]["messages"]
                               if m["role"] == "system"
                               and "Dữ liệu do ứng dụng cung cấp" in m["content"]
                               ][-1].split(chr(10), 1)[1])
        self.assertEqual(app_data["call_brief"], state["call_brief"])

    async def test_a_tool_loop_does_not_rebuild_the_brief_for_every_pass(self):
        """The orchestrator may run several passes in one turn and memory does not change
        between them, so the brief is composed once and read back, not recomputed.
        """
        from unittest.mock import patch

        import ecommerce_callcenter_agent.agent.nodes.brief as brief_node_module

        model = Model(call("route_identity", {"reason": "tra lại"}),
                      call("route_identity", {"reason": "tra lại lần nữa"}),
                      "Dạ em tư vấn cho chị ạ.")
        runtime = AgentRuntime(model)
        with patch.object(brief_node_module, "compact_call_brief",
                          wraps=brief_node_module.compact_call_brief) as composed:
            response = await runtime.run(request())
        self.assertEqual(response.status, "completed")
        # Retrieval runs once for the turn, so the node composing after it runs once.
        self.assertEqual(composed.call_count, 1)

    async def test_the_model_has_no_control_tool_for_retrieval(self):
        """Removed on purpose: code routes retrieval every turn, so a tool to ask for it
        only spent a round of the shared budget. A call to the old name is an unknown tool.
        """
        from ecommerce_callcenter_agent.agent.nodes.orchestrator import control_tools
        from ecommerce_callcenter_agent.guardrails.action import CONTROL_ROUTES

        names = {tool["function"]["name"] for tool in control_tools()}
        # select_customer picks among shared-phone candidates; it is not retrieval.
        self.assertEqual(names, {"route_identity", "select_customer"})
        self.assertNotIn("route_retrieval", CONTROL_ROUTES)




if __name__ == "__main__":
    unittest.main()
