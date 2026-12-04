"""Price guard on a staff line that also mentions a gift or free shipping."""
import asyncio
import unittest

from ecommerce_callcenter_agent.voice.copilot import Copilot


async def _quote(sku, call_date):
    return {"sku": sku, "final_price_vnd": 5_200_000, "list_price_vnd": 5_200_000}


class ClauseScopedOtherAmountTests(unittest.TestCase):
    def check(self, text):
        return asyncio.run(Copilot(_quote).check(text, call_date="2026-10-15"))

    def test_gift_and_free_shipping_do_not_hide_a_wrong_price(self):
        alerts = self.check("Dạ, máy lọc không khí AirPure Y hôm nay giá 4.200.000đ ạ, "
                            "tặng kèm lõi lọc và miễn phí vận chuyển.")
        self.assertEqual([(a.said, a.expected) for a in alerts], [(4_200_000, "5.200.000 ₫")])

    def test_amount_in_a_fee_clause_is_still_skipped(self):
        self.assertEqual(self.check("Dạ AirPure Y phí vận chuyển 30.000đ ạ."), [])

    def test_discount_shorthand_is_compared_to_the_discount_not_the_price(self):
        for text in (
            "AirPure X giảm cho chị 2 trăm",
            "AirPure X giảm cho chị 200.000d",
            "AirPure X giam cho chi 200k nhe",
            "AirPure X bot hai tram nha",
            "AirPure X giảm 2 trăm nghìn",
        ):
            with self.subTest(text=text):
                alerts = self.check(text)
                self.assertEqual([(a.said, a.expected, a.claim_kind) for a in alerts],
                                 [(200_000, "0 ₫", "discount")])

    def test_existing_discount_and_correct_sale_price_pass(self):
        async def sale_quote(sku, call_date):
            return {"sku": sku, "final_price_vnd": 5_000_000, "list_price_vnd": 5_200_000}

        copilot = Copilot(sale_quote)
        self.assertEqual(asyncio.run(copilot.check(
            "AirPure Y giảm 200k, còn 5.000.000d.", call_date="2026-10-15")), [])
        self.assertEqual(asyncio.run(copilot.check(
            "AirPure Y giảm còn 5.000.000d.", call_date="2026-10-15")), [])
        self.assertEqual(self.check("AirPure Y không giảm cho chị 2 trăm."), [])
        self.assertEqual(self.check("AirPure Y khong giam 200k."), [])
        self.assertEqual(self.check("AirPure Y giảm cho chị 2 trăm được không?"), [])


if __name__ == "__main__":
    unittest.main()
