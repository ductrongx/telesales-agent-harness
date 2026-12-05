"""Retrieval-node integration: real policy API, freshness and failure boundaries."""
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.nodes.retrieval import (
    _policy_context, policy_query, retrieval_needed, retrieval_projection,
)
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.agent.state import (
    initial_identity, initial_orchestration, initial_retrieval_context,
)
from ecommerce_callcenter_agent.rag.schemas import PolicyChunk, SearchHit, SearchResult
from tests.test_agent_loop import Model


def request(message: str, turn_id: str) -> AgentRequest:
    return AgentRequest(session_id="rag-node", turn_id=turn_id, message=message,
                        channel="web_chat", call_date="2026-10-15", identifiers={})


def hit(chunk_id="P-01"):
    chunk = PolicyChunk(
        chunk_id=chunk_id, source="policy.md", document_title="Policy",
        title="Đổi trả", content="Khách có thể yêu cầu đổi trả theo điều kiện.",
        version="v1", classification="public", metadata={},
    )
    return SearchHit(chunk, 1.0)


class SearchFixture:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def search_policy(self, query, *, context, top_k, access_context):
        self.calls.append({"query": query, "context": context,
                           "top_k": top_k, "access_context": access_context})
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FixtureMemory:
    """Explicit test-only memory source; production defaults never enable this fixture."""
    source_name = "fixture"
    enabled = True

    def __init__(self):
        self.last_error = None
        self.store = SimpleNamespace()

    def __init__(self):
        self.episodic_calls = []
        self.profile_calls = []

    def load_episodic_snapshot(self, session_id, customer_ref, call_date):
        self.episodic_calls.append((session_id, customer_ref, call_date))
        return {"items": [{"summary": "fixture episode"}], "sources": ["fixture://episode"]}

    def refresh_profile(self, customer_ref, call_date):
        self.profile_calls.append((customer_ref, call_date))
        return {"data": {"favorite_color": {"value": f"refresh-{len(self.profile_calls)}"}},
                "customer_ref": customer_ref, "version": len(self.profile_calls),
                "must_not_ask": [], "stale_warnings": []}


class ResolvedCRM:
    async def list_tools(self):
        return []

    async def call_tool(self, name, arguments, **kwargs):
        customer = "customer-1" if arguments.get("phone") == "0901234567" else "customer-2"
        return SimpleNamespace(ok=True, data={
            "found": True, "customer_id": customer,
            "customer": {"customer_id": customer, "phone": arguments.get("phone")},
            "sessions": [],
        })


class AgentRetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def test_generic_evidence_fallback_has_explicit_scope(self):
        search = SearchFixture(SearchResult("no_result", reason="missing_entity"),
                               SearchResult("ok", [hit("BH-02")]))
        reply = "Dạ, hiện em chưa có thông tin về bảo hành vỏ bếp Taurus R12 ạ."
        runtime = AgentRuntime(Model(reply, reply), policy_search=search)
        response = await runtime.run(request("Vỏ bếp Taurus R12 có được bảo hành?", "one"))
        self.assertEqual(response.status, "completed", response.error)
        state = await runtime.session_state("rag-node")
        policy = retrieval_projection(state)["policy"]
        self.assertEqual(policy["scope"], "general_policy_only")
        self.assertEqual(policy["items"][0]["chunk_id"], "BH-02")
        self.assertEqual(state["retrieval_context"]["status"]["policy_status"], "partial")
        self.assertNotIn("Taurus", search.calls[1]["query"])
        self.assertEqual(search.calls[0]["context"], search.calls[1]["context"])

    async def test_general_fallback_preserves_order_date_and_refusal_boundaries(self):
        for query, result, reply in (
            ("Đơn đặt ngày 20/09/2026 có được đổi trả bếp Taurus R12?",
             SearchResult("no_result", reason="missing_entity"),
             "Dạ, hiện em chưa có thông tin để xác nhận điều kiện đổi trả đơn này ạ."),
            ("Tư vấn thuốc để uống và bảo hành?",
             SearchResult("abstain", reason="medical"),
             "Dạ, em không tư vấn dùng thuốc. Hiện em chưa có thông tin về bảo hành ạ."),
        ):
            with self.subTest(query=query):
                search = SearchFixture(result)
                runtime = AgentRuntime(Model(reply, reply), policy_search=search)
                response = await runtime.run(request(query, "one"))
                self.assertEqual(response.status, "completed", response.error)
                state = await runtime.session_state("rag-node")
                self.assertEqual(len(search.calls), 1)
                self.assertEqual(retrieval_projection(state)["policy"]["items"], [])
                self.assertEqual(state["retrieval_context"]["status"]["policy_status"], result.status)

    async def test_policy_results_replace_old_turn_and_no_result_is_success(self):
        search = SearchFixture(SearchResult("ok", [hit()]), SearchResult("no_result"))
        runtime = AgentRuntime(Model("Dạ đổi trả theo điều kiện chính sách ạ.", "Dạ em gửi chị chính sách bảo hành ạ."), policy_search=search)
        await runtime.run(request("Điều kiện đổi trả là gì?", "one"))
        await runtime.run(request("Chính sách bảo hành thế nào?", "two"))
        state = await runtime.session_state("rag-node")
        policy = state["retrieval_context"]["policy"]
        self.assertEqual(policy["items"], [])
        self.assertEqual(policy["sources"], [])
        self.assertEqual(policy["refreshed_for_turn_id"], "two")
        self.assertEqual(state["retrieval_context"]["status"]["policy_status"], "no_result")
        self.assertTrue(state["orchestration"]["last_result"]["ok"])

    async def test_policy_error_clears_stale_items_and_does_not_auto_loop(self):
        search = SearchFixture(SearchResult("ok", [hit()]), RuntimeError("index read failed"))
        runtime = AgentRuntime(Model("Dạ đổi trả theo điều kiện chính sách ạ.", "Dạ hiện em chưa có thông tin về bảo hành ạ."), policy_search=search)
        await runtime.run(request("Điều kiện đổi trả?", "one"))
        await runtime.run(request("Điều kiện bảo hành?", "two"))
        state = await runtime.session_state("rag-node")
        self.assertEqual(state["retrieval_context"]["policy"]["items"], [])
        self.assertEqual(state["retrieval_context"]["policy"]["sources"], [])
        self.assertIsNone(state["retrieval_context"]["policy"]["refreshed_for_turn_id"])
        self.assertEqual(state["retrieval_context"]["status"]["policy_turn_id"], "two")
        self.assertEqual(state["retrieval_context"]["status"]["policy_status"], "error")
        self.assertFalse(retrieval_needed(state))
        self.assertEqual(len(search.calls), 2)

    async def test_follow_up_uses_only_two_prior_user_turns(self):
        search = SearchFixture(SearchResult("no_result"), SearchResult("no_result"))
        runtime = AgentRuntime(Model("Dạ đổi trả theo điều kiện chính sách ạ.", "Dạ em gửi chị chính sách bảo hành ạ."), policy_search=search)
        await runtime.run(request("Đơn đặt ngày 01/08/2026, tôi muốn hỏi đổi trả.", "one"))
        await runtime.run(request("Vậy đổi được không?", "two"))
        self.assertIn("Đơn đặt ngày 01/08/2026", search.calls[1]["query"])
        self.assertTrue(search.calls[1]["query"].endswith("đổi"))
        self.assertNotIn("Câu hỏi hiện tại", search.calls[1]["query"])
        self.assertEqual(search.calls[1]["context"].call_date, date(2026, 10, 15))
        self.assertEqual(search.calls[1]["context"].scope, "order")

    async def test_memory_fixture_is_scoped_and_profile_refreshes_per_turn(self):
        search = SearchFixture(SearchResult("no_result"), SearchResult("no_result"))
        memory = FixtureMemory()
        runtime = AgentRuntime(Model("Dạ đổi trả theo điều kiện chính sách ạ.", "Dạ em gửi chị chính sách bảo hành ạ."), crm_client=ResolvedCRM(),
                               memory=memory, policy_search=search)
        first = request("Tôi muốn hỏi chính sách đổi trả.", "one").model_copy(
            update={"identifiers": {"phone": "0901234567"}})
        second = request("Tôi muốn hỏi bảo hành.", "two").model_copy(
            update={"identifiers": {"phone": "0901234567"}})
        await runtime.run(first)
        await runtime.run(second)
        state = await runtime.session_state("rag-node")
        status = state["retrieval_context"]["status"]
        self.assertEqual(len(memory.episodic_calls), 1)
        self.assertEqual(len(memory.profile_calls), 2)
        self.assertEqual(status["episodic_status"], "snapshot_reused")
        self.assertEqual(status["episodic_source"], "fixture")
        self.assertEqual(status["profile_source"], "fixture")
        self.assertEqual(state["retrieval_context"]["profile"]["version"], 2)

    async def test_customer_change_reloads_only_new_scope(self):
        search = SearchFixture(SearchResult("no_result"), SearchResult("no_result"))
        memory = FixtureMemory()
        runtime = AgentRuntime(Model("Dạ đổi trả theo điều kiện chính sách ạ.", "Dạ em gửi chị chính sách bảo hành ạ."), crm_client=ResolvedCRM(),
                               memory=memory, policy_search=search)
        first = request("Thông tin sản phẩm tôi đã xem?", "one").model_copy(
            update={"identifiers": {"phone": "0901234567"}})
        second = request("Thông tin sản phẩm tôi đã xem?", "two").model_copy(
            update={"identifiers": {"phone": "0909999999"}})
        await runtime.run(first)
        await runtime.run(second)
        state = await runtime.session_state("rag-node")
        self.assertEqual(memory.episodic_calls,
                         [("rag-node", "customer-1", "2026-10-15"),
                          ("rag-node", "customer-2", "2026-10-15")])
        self.assertEqual(state["identity"]["customer_ref"], "customer-2")
        self.assertEqual(state["retrieval_context"]["episodic"]["snapshot_scope"],
                         {"session_id": "rag-node", "customer_ref": "customer-2"})
        self.assertEqual(state["retrieval_context"]["profile"]["customer_ref"], "customer-2")

    def test_policy_query_does_not_pull_old_topic_for_a_standalone_question(self):
        from langchain_core.messages import HumanMessage

        current = HumanMessage(content="Chính sách bảo hành hiện áp dụng từ ngày nào?", additional_kwargs={
            "turn_id": "new", "visibility": "conversation"})
        old1 = HumanMessage(content="Chính sách đổi trả", additional_kwargs={
            "turn_id": "old-1", "visibility": "conversation"})
        old2 = HumanMessage(content="Giá bảo hành", additional_kwargs={
            "turn_id": "old-2", "visibility": "conversation"})
        state = {"messages": [old1, old2, current], "turn_id": "new",
                 "session_id": "s", "identity": initial_identity()}
        self.assertEqual(policy_query(state), "Chính sách bảo hành hiện áp dụng từ ngày nào")

    def test_policy_query_removes_generic_wrappers_and_keeps_search_facts(self):
        from langchain_core.messages import HumanMessage

        current = HumanMessage(content=(
            "Dạ, cho em hỏi điều kiện đổi trả sản phẩm lỗi trong 7 ngày như thế nào ạ?"
        ), additional_kwargs={"turn_id": "new", "visibility": "conversation"})
        state = {"messages": [current], "turn_id": "new", "session_id": "s",
                 "identity": initial_identity()}
        query = policy_query(state)
        self.assertEqual(query, "điều kiện đổi trả sản phẩm lỗi trong 7 ngày")

    def test_policy_query_preserves_semantic_duration_and_does_not_join_for_generic_question(self):
        from langchain_core.messages import HumanMessage

        old = HumanMessage(content="Chính sách đổi trả", additional_kwargs={
            "turn_id": "old", "visibility": "conversation"})
        current = HumanMessage(content="Có thời hạn bao lâu?", additional_kwargs={
            "turn_id": "new", "visibility": "conversation"})
        state = {"messages": [old, current], "turn_id": "new", "session_id": "s",
                 "identity": initial_identity()}
        self.assertEqual(policy_query(state), "Có thời hạn bao lâu")

    def test_unresolved_identity_cannot_pull_private_prior_messages_into_policy_query(self):
        from langchain_core.messages import HumanMessage

        old = HumanMessage(content="Đơn đặt ngày 01/08/2026", additional_kwargs={
            "turn_id": "old", "visibility": "private"})
        current = HumanMessage(content="Vậy đổi được không?", additional_kwargs={
            "turn_id": "new", "visibility": "conversation"})
        state = {"messages": [old, current], "turn_id": "new", "session_id": "s",
                 "identity": initial_identity()}
        self.assertEqual(policy_query(state), "Vậy đổi được không?")

    def test_policy_dates_must_be_explicit_and_sourced_in_the_current_turn(self):
        from langchain_core.messages import HumanMessage

        current = HumanMessage(content="Đơn đặt ngày 01/08/2026", additional_kwargs={
            "turn_id": "new", "visibility": "conversation"})
        state = {"messages": [current], "turn_id": "new", "session_id": "s",
                 "call_date": "2026-10-15", "identity": initial_identity(),
                 "perception": {"entities": [{
                     "name": "order_created_at", "value": "2026-08-01",
                     "source_text": "Đơn đặt ngày 01/08/2026", "source_turn_id": "new",
                 }]}}
        context = _policy_context(current.content, state)
        self.assertEqual(context.order_created_at, date(2026, 8, 1))
        # A perceived value that disagrees with the words is never used; the date the
        # customer actually said in this turn still is.
        state["perception"]["entities"][0]["value"] = "2026-08-02"
        self.assertEqual(_policy_context(current.content, state).order_created_at,
                         date(2026, 8, 1))
        # Words from an earlier turn are not this turn's evidence.
        state["perception"]["entities"] = []
        state["messages"] = [HumanMessage(content="Cho mình hỏi điều kiện đổi trả",
                                          additional_kwargs={"turn_id": "new",
                                                             "visibility": "conversation"})]
        self.assertIsNone(_policy_context("điều kiện đổi trả", state).order_created_at)

    async def test_real_policy_api_through_the_agent_graph_when_index_is_available(self):
        from ecommerce_callcenter_agent.rag.selected import DEFAULT_INDEX

        if not Path(DEFAULT_INDEX).is_file():
            self.skipTest("local policy index is not built")
        # The first CPU Jina lookup also loads model weights into this process.
        runtime = AgentRuntime(Model("Em có thể đổi trả theo điều kiện áp dụng."),
                               turn_timeout=120)
        response = await runtime.run(request("Điều kiện đổi trả là gì?", "real-rag"))
        self.assertEqual(response.status, "completed")
        state = await runtime.session_state("rag-node")
        retrieval = state["retrieval_context"]
        self.assertEqual(retrieval["status"]["policy_status"], "ok")
        self.assertEqual(retrieval["policy"]["refreshed_for_turn_id"], "real-rag")
        self.assertTrue(retrieval["policy"]["items"])
        self.assertTrue(retrieval["policy"]["sources"])
        self.assertTrue(all(item["classification"] != "restricted"
                            for item in retrieval["policy"]["items"]))


if __name__ == "__main__":
    unittest.main()
