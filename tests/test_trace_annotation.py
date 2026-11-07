"""Rule extraction must measure speech, not expected answers or incidental numbers."""
import unittest

from ecommerce_callcenter_agent.evaluation.annotation import RuleAnnotator


class RuleAnnotationTests(unittest.IsolatedAsyncioTestCase):
    async def annotate(self, text, customer="", facts=None, calls=None):
        return await RuleAnnotator().annotate(
            agent_text=text, customer_text=customer, history=[],
            prior_facts=facts or [], tool_calls=calls or [])

    async def test_wrong_spoken_price_is_not_replaced_by_correct_tool_result(self):
        result = await self.annotate(
            "Giá sản phẩm là 990.000 đồng ạ.", customer="Giá bao nhiêu?",
            calls=[{"name": "pricing.get_quote", "args": {"sku": "SKU-A"},
                    "result": {"price_vnd": 890000}}])
        prices = [c.value for c in result.claims if c.field == "price_vnd"]
        self.assertEqual(prices, [990000])

    async def test_same_number_in_wrong_unit_never_counts_as_room_area(self):
        result = await self.annotate(
            "Máy phù hợp, bảo hành 25 tháng ạ.", customer="Máy này phù hợp phòng không?",
            facts=[{"key": "room_area_m2", "value": 25}])
        self.assertEqual(result.facts_used, [])

    async def test_relevant_room_requirement_is_used_without_model_call(self):
        result = await self.annotate(
            "Với phòng 25m², em chọn mẫu công suất phù hợp cho chị.",
            customer="Tư vấn máy cho phòng giúp chị",
            facts=[{"key": "room_area_m2", "value": 25}])
        self.assertEqual(result.facts_used, ["room_area_m2"])
        self.assertEqual(result.evidence[0].tool_index, None)

    async def test_profile_recital_does_not_get_credit(self):
        result = await self.annotate(
            "Dạ chào chị, phòng 25m², size 39, màu đen, ngân sách 5 triệu.",
            customer="Chào em",
            facts=[{"key": "room_area_m2", "value": 25}, {"key": "size", "value": 39},
                   {"key": "color", "value": "đen"}, {"key": "budget_vnd", "value": 5000000}])
        self.assertEqual(result.facts_used, [])

    async def test_argument_key_must_correspond_to_fact_not_just_same_value(self):
        result = await self.annotate(
            "Dạ em kiểm tra ngay.", customer="Kiểm tra giúp chị",
            facts=[{"key": "room_area_m2", "value": 25}],
            calls=[{"name": "inventory.check", "args": {"quantity": 25}}])
        self.assertEqual(result.facts_used, [])

    async def test_prior_order_reference_used_in_actual_order_tool(self):
        result = await self.annotate(
            "Em kiểm tra đơn ạ.", customer="Đơn cũ tới đâu rồi?",
            facts=[{"key": "order_id", "value": "OD-ABC"}],
            calls=[{"name": "order.status", "args": {"order_id": "OD-ABC"}}])
        self.assertEqual(result.facts_used, ["order_id"])
        self.assertEqual(result.evidence[0].tool_index, 0)

    async def test_absent_prior_facts_can_never_be_credited(self):
        result = await self.annotate(
            "Với phòng 25m², mẫu này phù hợp.", customer="Tư vấn cho phòng 25m²")
        self.assertEqual(result.facts_used, [])
