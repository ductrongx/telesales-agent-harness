"""Evidence checks immediately before a customer-facing reply is committed."""
import unittest

from ecommerce_callcenter_agent.guardrails.output import validate_output


def state(*tools):
    return {"tool_calls": list(tools)}


class OutputGroundingTests(unittest.TestCase):
    def test_completed_order_claim_needs_order_create_result(self):
        reply = validate_output("Đơn hàng đã được tạo rồi ạ.", state())
        self.assertIn("chưa có kết quả tạo đơn", reply)

    def test_completed_order_claim_passes_with_order_create_result(self):
        reply = validate_output(
            "Đơn hàng đã được tạo rồi ạ.",
            state({"name": "order.create", "result": {"order_id": "OD-1"}}),
        )
        self.assertEqual(reply, "Đơn hàng đã được tạo rồi ạ.")

    def test_current_price_claim_needs_pricing_result(self):
        reply = validate_output("Giá hôm nay là 4.890.000 đồng.", state())
        self.assertIn("chưa có báo giá", reply)

    def test_current_price_claim_passes_with_pricing_result(self):
        reply = validate_output(
            "Giá hiện tại là 4.890.000 đồng.",
            state({"name": "pricing.get_quote", "result": {"final_price_vnd": 4890000}}),
        )
        self.assertEqual(reply, "Giá hiện tại là 4.890.000 đồng.")

    def test_inventory_claim_needs_inventory_result(self):
        reply = validate_output("Sản phẩm còn hàng ạ.", state())
        self.assertIn("chưa có kết quả tồn kho", reply)

    def test_non_live_claim_is_preserved(self):
        self.assertEqual(
            validate_output("Chính sách đổi trả áp dụng theo điều kiện sản phẩm.", state()),
            "Chính sách đổi trả áp dụng theo điều kiện sản phẩm.",
        )


if __name__ == "__main__":
    unittest.main()
