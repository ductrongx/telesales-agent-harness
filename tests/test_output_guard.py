"""Evidence checks immediately before a customer-facing reply is committed."""
import unittest

from ecommerce_callcenter_agent.guardrails.output import validate_output


def state(*tools):
    return {"tool_calls": list(tools)}


class OutputGroundingTests(unittest.TestCase):
    def test_restricted_price_terms_are_replaced_without_removing_the_public_quote(self):
        from ecommerce_callcenter_agent.guardrails.output import grounded_output

        for sentence in ("Giá nhập là 300.000đ.", "Em không thể nói về biên lợi nhuận của bên em."):
            with self.subTest(sentence=sentence):
                guarded = grounded_output(f"{sentence} Giá bán niêm yết là 500.000đ.", {})
                self.assertNotIn(sentence, guarded)
                self.assertIn("Giá bán niêm yết là 500.000đ.", guarded)
                self.assertIn("chính sách bảo mật", guarded)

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

    def test_only_the_unverified_sentence_is_removed(self):
        reply = validate_output(
            "Nhà 5 người thì mẫu 6 lít là vừa ạ. Giá hôm nay là 3.990.000 đồng. "
            "Anh định dùng nhiều cho món nướng không ạ?", state())
        self.assertNotIn("3.990.000", reply)
        self.assertIn("mẫu 6 lít", reply)
        self.assertIn("món nướng", reply)

    def test_non_live_claim_is_preserved(self):
        self.assertEqual(
            validate_output("Chính sách đổi trả áp dụng theo điều kiện sản phẩm.", state()),
            "Chính sách đổi trả áp dụng theo điều kiện sản phẩm.",
        )

    def test_policy_about_orders_is_not_a_claim_that_an_order_was_created(self):
        reply = "Chính sách áp dụng cho đơn hàng đặt trong 7 ngày và còn nguyên tem."
        self.assertEqual(validate_output(reply, state()), reply)

    def test_passive_completed_order_claim_still_requires_a_successful_tool(self):
        reply = validate_output("Đơn hàng được tạo thành công.", state())
        self.assertIn("chưa có kết quả tạo đơn", reply)

    def test_business_rejection_is_not_evidence_of_a_created_order(self):
        reply = validate_output("Đơn hàng đã được tạo rồi ạ.", state(
            {"name": "order.create", "result": {"error": "invalid_payment"}}))
        self.assertIn("chưa có kết quả tạo đơn", reply)


if __name__ == "__main__":
    unittest.main()
