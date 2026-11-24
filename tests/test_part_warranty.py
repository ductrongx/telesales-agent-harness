"""A warranty term stated for a part has to be that part's own, in a source that says so."""
import json
import unittest

from langchain_core.messages import ToolMessage

from ecommerce_callcenter_agent.agent.verifier import bind_part_warranty

POLICY = {"retrieval_context": {"policy": {"items": [{"content": (
    "## Bảo hành 12 tháng\nLỗi kỹ thuật do nhà sản xuất: motor, bo mạch, cảm biến, nguồn. "
    "Không bảo hành: hao mòn tự nhiên (màng lọc, lõi lọc, pin).")}]}}}


class PartWarrantyTests(unittest.TestCase):
    def test_the_product_term_given_to_a_part_is_not_stated(self):
        for reply, part in (("Motor của quạt được bảo hành 12 tháng. Quạt còn hàng ạ.", "motor"),
                            ("Dạ máy nén bảo hành tới 24 tháng ạ.", "máy nén")):
            with self.subTest(reply=reply):
                text, parts = bind_part_warranty(reply, POLICY)
                self.assertEqual(parts, [part])
                self.assertIn(f"chưa có thông tin về thời hạn bảo hành riêng của {part}", text)
                self.assertNotIn("12 tháng", text.split("ạ.")[0])

    def test_terms_that_belong_to_the_product_or_name_no_term_stand(self):
        for reply in ("Quạt bảo hành 12 tháng ạ.",
                      "Máy bảo hành 12 tháng, không bảo hành màng lọc ạ.",
                      "Motor được bảo hành khi lỗi kỹ thuật do nhà sản xuất ạ."):
            with self.subTest(reply=reply):
                self.assertEqual(bind_part_warranty(reply, POLICY), (reply, []))

    def test_a_part_term_a_source_states_stands(self):
        state = {"messages": [ToolMessage(content=json.dumps(
            {"ok": True, "data": {"note": "Máy nén bảo hành 10 năm"}}, ensure_ascii=False), tool_call_id="c1")]}
        reply = "Máy nén được bảo hành 10 năm ạ."
        self.assertEqual(bind_part_warranty(reply, state), (reply, []))


if __name__ == "__main__":
    unittest.main()
