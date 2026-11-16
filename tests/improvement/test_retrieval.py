import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.nodes.orchestrator import exemplar_query
from ecommerce_callcenter_agent.improvement.candidates import infer_intent
from ecommerce_callcenter_agent.improvement.exemplars import retrieve
from ecommerce_callcenter_agent.improvement.models import EvidenceRef, Exemplar
from ecommerce_callcenter_agent.improvement.store import ImprovementStore


def example(identifier="ex_order", intent="order_confirmation", **kwargs):
    return Exemplar(id=identifier, intent=intent, tags=[intent],
                    situation="Khách xác nhận đặt hàng sau báo giá.",
                    customer_utterance_pattern="Tôi xác nhận đặt hàng.",
                    agent_response_pattern="Em xác nhận nhu cầu của anh.",
                    strategy=["Xác nhận nhu cầu"], guardrails=["Kiểm tra bằng công cụ"],
                    source_refs=[EvidenceRef(run_id="dev", scenario_id="S1", call="call_1",
                                             evidence_ref="dev#S1/call_1/turn/2")], **kwargs)


class RetrievalTests(unittest.TestCase):
    def test_tool_rounds_keep_current_customer_query_and_ignore_previous_turns(self):
        messages = [HumanMessage(content="Tôi đặt hàng", additional_kwargs={"turn_id": "old"}),
                    HumanMessage(content="Tôi chưa đặt hàng", additional_kwargs={"turn_id": "now"}),
                    AIMessage(content="Tạo đơn"),
                    ToolMessage(content='{"order": "đặt hàng"}', tool_call_id="t")]
        state = {"turn_id": "now", "messages": messages}
        self.assertEqual(exemplar_query(state), "Tôi chưa đặt hàng")
        self.assertEqual(retrieve([example()], exemplar_query(state)), [])
        self.assertEqual(exemplar_query({**state, "turn_id": "missing"}), "")

    def test_intent_preserves_negation_and_distinguishes_support_from_confirmation(self):
        for text in ("Tôi chưa muốn đặt hàng", "Không đặt hàng đâu", "Đặt hàng thế nào?",
                     "Nếu còn hàng thì tôi đặt hàng", "Tôi chỉ hỏi giá trước",
                     "Tôi muốn biết giá trước khi quyết định đặt hàng",
                     "Kiểm tra giá để tôi xác nhận đặt hàng sau"):
            with self.subTest(text=text):
                self.assertNotEqual(infer_intent(text), "order_confirmation")
                self.assertEqual(retrieve([example()], text), [])
        for text in ("Hủy đơn giúp tôi", "Đổi trả trong bao lâu?", "Đơn của tôi đến đâu?"):
            self.assertEqual(infer_intent(text), "other")
        self.assertEqual(infer_intent("Tôi xác nhận đặt hàng"), "order_confirmation")
        self.assertEqual(retrieve([example()], "Tôi xác nhận đặt hàng")[0].id, "ex_order")
        self.assertEqual(infer_intent("Giá cao quá"), "price_objection")
        self.assertEqual(infer_intent("Tư vấn chọn màu"), "product_selection")

    def test_tags_cannot_override_intent_and_generic_words_do_not_match(self):
        wrong = example().model_copy(update={"tags": ["product_consideration"]})
        self.assertEqual(retrieve([wrong], "Tôi muốn mua một sản phẩm"), [])
        vague = example(intent="product_consideration")
        self.assertEqual(retrieve([vague], "Tôi muốn mua một sản phẩm"), [])

    def test_cleanup_preserves_release_history_but_retires_legacy_active_release(self):
        with ImprovementStore(":memory:") as store:
            old = example()
            new = example("ex_new", extractor_version="c5-exemplar-extractor-v2")
            for item in (old, new):
                store.create_proposal(item, "fixture", [])
                store.review(item.id, "approve", "operator", "fixture")
            store.create_release("old", [old.id], "operator")
            store.activate("old", "operator", "fixture")
            self.assertEqual(store.supersede_legacy(actor_id="operator", reason="Cleanup"), [old.id])
            self.assertIsNone(store.active_release_id())
            self.assertEqual([row["id"] for row in store.proposals()], [new.id])
            self.assertEqual(store.proposal(old.id)["status"], "superseded")
            self.assertIsNotNone(store._release("old")[0])
            with self.assertRaises(ValueError):
                store.create_release("invalid", [old.id], "operator")
            with self.assertRaises(ValueError):
                store.activate("old", "operator", "Do not restore retired templates")
            self.assertEqual(store.supersede_legacy(actor_id="operator", reason="Cleanup"), [])


if __name__ == "__main__":
    unittest.main()
