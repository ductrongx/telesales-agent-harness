"""Consumer-visible validation and graph update invariants."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage
from langgraph.graph import END, START, StateGraph

from ecommerce_callcenter_agent.agent.contracts import (
    AgentRequest, AgentResponse, Entity, IdentityResult, PerceptionResult, PlanDecision,
)
from ecommerce_callcenter_agent.agent.state import AgentState


class ContractTests(unittest.TestCase):
    def test_request_rejects_self_asserted_verification_and_invalid_dates(self):
        request = dict(session_id="s1", turn_id="t1", message="Chào bạn", channel="web_chat",
                       call_date="2026-10-15", identifiers={})
        for patch in ({"verified": True}, {"message": " \n"}, {"turn_id": 1},
                      {"call_date": "2026-02-30"}, {"call_date": "20261015"},
                      {"identifiers": {"verified": "true"}}, {"identifiers": {"phone": " "}}):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                AgentRequest.model_validate(request | patch)

    def test_perception_preserves_source_and_rejects_unknown_entity_value(self):
        entity = dict(name="budget_vnd", value=5000000, source_turn_id="t1",
                      source_text="dưới 5 triệu")
        result = PerceptionResult(intent="product_search", entities=[entity], uncertainties=[])
        self.assertEqual(result.entities[0].source_text, "dưới 5 triệu")
        for patch in ({"value": None}, {"source_turn_id": ""}, {"verified": True}):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                Entity.model_validate(entity | patch)

    def test_intent_accepts_open_labels_but_rejects_missing_meaning(self):
        for intent in ("hoi_chinh_sach_bao_hanh", "muốn so sánh và hẹn gọi lại"):
            with self.subTest(intent=intent):
                result = PerceptionResult(intent=intent, entities=[], uncertainties=[])
                self.assertEqual(result.intent, intent)
        for intent in ("", " \n", None, 123):
            with self.subTest(intent=intent), self.assertRaises(ValidationError):
                PerceptionResult(intent=intent, entities=[], uncertainties=[])

    def test_identity_result_candidate_invariants(self):
        base = dict(identity_status="unresolved", customer_ref=None, reason="no_identifier",
                    identifiers={}, matches=[], identity_changed=False)
        for patch in (
            {"identity_status": "resolved", "reason": "resolved"},
            {"identity_status": "resolved", "customer_ref": "c1", "reason": "resolved",
             "matches": [{"customer_id": "c2"}]},
            {"identity_status": "ambiguous", "reason": "multiple_candidates",
             "matches": [{"customer_id": "c1"}]},
            {"identity_status": "not_found", "reason": "not_found",
             "matches": [{"customer_id": "c1"}]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                IdentityResult.model_validate(base | patch)
        resolved = IdentityResult.model_validate(base | {
            "identity_status": "resolved", "customer_ref": "c1", "reason": "resolved",
            "matches": [{"customer_id": "c1"}],
        })
        self.assertEqual(resolved.customer_ref, "c1")

    def test_response_distinguishes_absent_result_from_actual_null(self):
        response = AgentResponse(
            session_id="s1", turn_id="t1", status="completed", reply="Chưa đủ thông tin.",
            identity_status="unresolved", stop_reason="tool_error", error=None,
            tool_calls=[{"name": "catalog.search", "args": {}},
                        {"name": "catalog.search", "args": {}, "result": None}],
        )
        calls = response.model_dump()["tool_calls"]
        self.assertNotIn("result", calls[0])
        self.assertIn("result", calls[1])
        self.assertIsNone(calls[1]["result"])
        with self.assertRaises(ValidationError):
            AgentResponse.model_validate(response.model_dump() | {
                "tool_calls": [{"name": "catalog.search", "args": {}, "status": "ok"}],
            })

    def test_staff_owned_and_failed_turns_cannot_emit_agent_reply(self):
        base = dict(session_id="s1", turn_id="t1", reply="AI trả lời", identity_status="unresolved",
                    tool_calls=[], error=None)
        for status, reason in (("staff_owned", "staff_owned"), ("failed", "error")):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                AgentResponse.model_validate(base | {"status": status, "stop_reason": reason})
        with self.assertRaises(ValidationError):
            AgentResponse.model_validate(base | {"status": "completed", "stop_reason": "error"})

    def test_plan_cannot_mix_final_reply_and_tool_execution(self):
        plan = dict(action="respond", stage="S3", missing_slots=[], tool_calls=[],
                    evidence_refs=[], stop_reason="final", draft_text="Xin chào")
        for patch in ({"tool_calls": [{"name": "catalog.search", "args": {}}]},
                      {"draft_text": None}, {"action": "tool", "draft_text": None}):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                PlanDecision.model_validate(plan | patch)

    def test_graph_replaces_perception_and_updates_messages_by_id(self):
        graph = StateGraph(AgentState)

        def update(state):
            return {
                "messages": [HumanMessage(content="Đã sửa", id="customer"),
                             RemoveMessage(id="private"), AIMessage(content="Xin chào", id="reply")],
                "perception": {"intent": "greeting", "entities": [], "uncertainties": []},
            }

        graph.add_node("update", update)
        graph.add_edge(START, "update")
        graph.add_edge("update", END)
        result = graph.compile().invoke({
            "messages": [HumanMessage(content="Cũ", id="customer"),
                         AIMessage(content="Dữ liệu riêng", id="private")],
            "perception": {"intent": "stock_query", "entities": [{"name": "sku"}],
                           "uncertainties": ["cũ"]},
            "session_id": "s1",
        })
        self.assertEqual([(m.id, m.content) for m in result["messages"]],
                         [("customer", "Đã sửa"), ("reply", "Xin chào")])
        self.assertEqual(result["perception"],
                         {"intent": "greeting", "entities": [], "uncertainties": []})
        self.assertEqual(result["session_id"], "s1")


if __name__ == "__main__":
    unittest.main()
