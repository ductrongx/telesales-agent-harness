"""A size stated about the customer's order must come from a tool or from the customer."""
import json
import unittest

from langchain_core.messages import HumanMessage, ToolMessage

from ecommerce_callcenter_agent.agent.verifier import (
    drop_unsupported, retry_feedback, unsupported_claims, unsupported_order_sizes,
)


def state(customer: str, order: dict) -> dict:
    return {"messages": [
        HumanMessage(content=customer),
        ToolMessage(content=json.dumps({"ok": True, "data": {"orders": [order]}}),
                    tool_call_id="c1"),
    ]}


PARENT_ONLY = {"order_id": "SRC-OD-1", "sku": "SKU-SN-RUN2", "status": "delivered"}


class OrderSizeTests(unittest.TestCase):
    def test_a_size_the_order_does_not_hold_is_flagged(self):
        current = state("Chị muốn đổi lên lớn hơn một size.", PARENT_ONLY)
        claims = unsupported_order_sizes("Dạ chị đặt size 40, size kế tiếp là 41 ạ.", current)
        self.assertEqual([claim.value for claim in claims], [40])
        self.assertIn("order:size", {claim.kind for claim in unsupported_claims(
            "Dạ chị đặt size 40, size kế tiếp là 41 ạ.", current)})

    def test_the_customer_saying_their_size_is_a_source(self):
        current = state("Anh mới nhận giày mà size 39 hơi chật.", PARENT_ONLY)
        self.assertEqual(unsupported_order_sizes("Dạ anh đặt size 39 nên đổi lên 40 ạ.", current), [])

    def test_a_variant_sku_in_the_order_is_a_source(self):
        order = {**PARENT_ONLY, "sku": "SKU-SN-CAS-39-DEN"}
        current = state("Đổi size giúp anh.", order)
        self.assertEqual(unsupported_order_sizes("Dạ đơn của anh là size 39 màu đen ạ.", current), [])

    def test_suggesting_or_asking_a_size_is_not_a_claim_about_the_order(self):
        current = state("Chị muốn đổi size.", PARENT_ONLY)
        self.assertEqual(unsupported_order_sizes(
            "Chị đang đi size nào ạ? Size 41 còn màu đen, chị thử size 41 nhé.", current), [])

    def test_the_sentence_is_dropped_and_the_feedback_names_the_order(self):
        current = state("Chị muốn đổi lên lớn hơn một size.", PARENT_ONLY)
        reply = "Dạ chị đặt size 40 ạ. Chị cho em biết màu chị muốn nhé."
        kept, missing = drop_unsupported(reply, current)
        self.assertNotIn("size 40", kept)
        self.assertIn("màu chị muốn", kept)
        self.assertIn("size trên đơn", retry_feedback(missing))


if __name__ == "__main__":
    unittest.main()
